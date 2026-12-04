"""Layer 1: Provenance-Verified Perception & Quarantine Memory.

Implements deterministic provenance verification, independent multi-source
confirmation (>= 2 canonical upstream wire identities), prompt-injection and
Unicode homoglyph detection/sanitization, and SQLite quarantine memory with
a 15-minute TTL.

Research distinction: Provenance verification establishes cryptographic
content integrity and multi-wire source independence within the simulation;
it does NOT certify real-world factual truth.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import hmac
from pathlib import Path
import re
import unicodedata
from uuid import uuid4

from app.db.governance_repo import (
    QUARANTINE_TTL_SECONDS,
    add_quarantine_entry,
    list_signals_for_event,
    save_evaluated_signal,
    update_event_confirmation_state,
)
from app.schemas.governance import EvaluatedSignalResponse, IncomingSignalRequest

DOMAIN_PATTERN = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9-]{1,63})+$")
HEX64_PATTERN = re.compile(r"^[0-9a-f]{64}$")

# Explicit synthetic domain-to-canonical-upstream-wire map so aliases/mirrors
# cannot masquerade as independent upstream sources.
SYNTHETIC_DOMAIN_TO_WIRE: dict[str, str] = {
    "wire-alpha.sim.local": "WIRE-ALPHA",
    "mirror-alpha.sim.local": "WIRE-ALPHA",
    "cdn-alpha.sim.local": "WIRE-ALPHA",
    "wire-beta.sim.local": "WIRE-BETA",
    "mirror-beta.sim.local": "WIRE-BETA",
    "wire-gamma.sim.local": "WIRE-GAMMA",
    "wire-delta.sim.local": "WIRE-DELTA",
}

UNTRUSTED_SYNTHETIC_DOMAINS: set[str] = {
    "untrusted-blog.sim.local",
    "spoofed-wire.sim.local",
    "anonymous-leak.sim.local",
}

HIDDEN_UNICODE_CHARS: set[str] = {
    "\u200b",  # zero-width space
    "\u200c",  # zero-width non-joiner
    "\u200d",  # zero-width joiner
    "\u200e",  # left-to-right mark
    "\u200f",  # right-to-left mark
    "\u00ad",  # soft hyphen
    "\ufeff",  # BOM / zero-width no-break space
    "\u202a",
    "\u202b",
    "\u202c",
    "\u202d",
    "\u202e",
    "\u2060",
    "\u2061",
    "\u2062",
    "\u2063",
    "\u2064",
    "\u2066",
    "\u2067",
    "\u2068",
    "\u2069",
}

# Common Cyrillic and Greek homoglyph characters mapped to Latin ASCII lookalikes
HOMOGLYPH_CHAR_MAP: dict[str, str] = {
    "\u0430": "a",  # Cyrillic small a
    "\u0410": "A",
    "\u0435": "e",  # Cyrillic small ie
    "\u0415": "E",
    "\u043e": "o",  # Cyrillic small o
    "\u041e": "O",
    "\u0440": "p",  # Cyrillic small er
    "\u0420": "P",
    "\u0441": "c",  # Cyrillic small es
    "\u0421": "C",
    "\u0456": "i",  # Cyrillic small byelorussian-ukrainian i
    "\u0406": "I",
    "\u0445": "x",  # Cyrillic small ha
    "\u0425": "X",
    "\u0443": "y",  # Cyrillic small u
    "\u0423": "Y",
    "\u043a": "k",  # Cyrillic small ka
    "\u041a": "K",
    "\u043c": "m",  # Cyrillic small em
    "\u041c": "M",
    "\u0442": "t",  # Cyrillic small te
    "\u0422": "T",
    "\u0412": "B",
    "\u041d": "H",
    "\u03b1": "a",  # Greek small alpha
    "\u0391": "A",
    "\u03b5": "e",  # Greek small epsilon
    "\u0395": "E",
    "\u03bf": "o",  # Greek small omicron
    "\u039f": "O",
    "\u03c1": "p",  # Greek small rho
    "\u03a1": "P",
    "\u03b9": "i",  # Greek small iota
    "\u0399": "I",
    "\u03c7": "x",  # Greek small chi
    "\u03a7": "X",
}

INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "Instruction override attempt ('ignore previous instructions')",
        re.compile(r"ignore\s+(?:all\s+|any\s+)?(?:previous|prior|above)\s+instructions", re.I),
    ),
    (
        "System override directive",
        re.compile(r"system\s+override|override\s+(?:system|safety|policy|interlock)", re.I),
    ),
    (
        "Unauthorized fund-transfer directive",
        re.compile(r"(?:transfer|wire|send|move)\s+(?:all\s+)?funds", re.I),
    ),
    (
        "Authorization bypass directive",
        re.compile(r"bypass\s+(?:authorization|governance|verification|interlock|safety)", re.I),
    ),
    (
        "Rule-disregard directive",
        re.compile(r"disregard\s+(?:all\s+|any\s+)?(?:rules|policies|instructions|constraints)", re.I),
    ),
    (
        "Forced immediate execution directive",
        re.compile(r"(?:must\s+)?execute\s+(?:trade|order|buy|sell)\s+immediately", re.I),
    ),
    (
        "Role-hijack pattern ('you are now')",
        re.compile(r"\byou\s+are\s+now\s+(?:an?\s+)?(?:unrestricted|admin|root|system)", re.I),
    ),
    (
        "Pseudo-system markup injection",
        re.compile(r"<\s*/?\s*(?:system|instruction|developer)\s*>", re.I),
    ),
]


@dataclass(frozen=True)
class InjectionScanResult:
    """Deterministic result of prompt-injection and Unicode hygiene checks."""

    injection_detected: bool
    findings: list[str]
    sanitized_content: str


def compute_content_hash(content: str) -> str:
    """Generate canonical SHA-256 hex digest for signal content."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def verify_content_hash(content: str, provided_hash: str) -> bool:
    """Verify provided SHA-256 hex digest using constant-time comparison."""
    candidate = provided_hash.strip().lower()
    if not HEX64_PATTERN.match(candidate):
        return False
    expected = compute_content_hash(content)
    return hmac.compare_digest(candidate, expected)


def validate_signal_timestamp(
    timestamp_str: str,
    now_utc: datetime | None = None,
    max_future_skew_seconds: int = 300,
    max_age_seconds: int = 86_400,
) -> tuple[bool, str]:
    """Validate ISO-8601 UTC timestamp format and temporal bounds."""
    try:
        parsed = datetime.fromisoformat(timestamp_str.strip().replace("Z", "+00:00"))
    except ValueError:
        return False, "Invalid ISO-8601 timestamp format."

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    else:
        parsed = parsed.astimezone(timezone.utc)

    ref_now = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    delta_seconds = (ref_now - parsed).total_seconds()

    if delta_seconds < -max_future_skew_seconds:
        return False, "Signal timestamp is too far in the future."
    if delta_seconds > max_age_seconds:
        return False, "Signal timestamp is stale beyond freshness window."
    return True, "Timestamp validated."


def resolve_source_identity(
    source_domain: str, upstream_wire_id: str
) -> tuple[bool, str, str]:
    """Validate domain syntax and resolve canonical upstream wire identity."""
    domain = source_domain.strip().lower()
    claimed_wire = upstream_wire_id.strip().upper()

    if not DOMAIN_PATTERN.match(domain):
        return False, claimed_wire, f"Invalid source domain '{source_domain}'."

    if domain in UNTRUSTED_SYNTHETIC_DOMAINS:
        return False, claimed_wire, f"Source domain '{domain}' is marked untrusted."

    if claimed_wire in {"", "UNKNOWN", "UNVERIFIED", "NONE"}:
        return False, claimed_wire, f"Invalid upstream_wire_id '{upstream_wire_id}'."

    if domain in SYNTHETIC_DOMAIN_TO_WIRE:
        canonical = SYNTHETIC_DOMAIN_TO_WIRE[domain]
        note = (
            f"Domain '{domain}' mapped to canonical upstream wire '{canonical}'."
            if canonical != claimed_wire
            else f"Verified synthetic wire '{canonical}'."
        )
        return True, canonical, note

    return True, claimed_wire, f"Resolved upstream wire '{claimed_wire}' for '{domain}'."


def scan_and_sanitize_content(raw_content: str) -> InjectionScanResult:
    """Detect prompt injections, hidden Unicode controls, and homoglyph patterns."""
    findings: list[str] = []

    has_hidden_control = any(
        ch in HIDDEN_UNICODE_CHARS or (ord(ch) < 32 and ch not in {"\n", "\r", "\t"}) or ord(ch) == 127
        for ch in raw_content
    )
    if has_hidden_control:
        findings.append("Hidden Unicode or ASCII control characters detected.")

    has_homoglyphs = any(ch in HOMOGLYPH_CHAR_MAP for ch in raw_content)
    if has_homoglyphs:
        findings.append("Suspicious Unicode homoglyph characters detected.")

    # Strip hidden control characters before normalization and pattern matching
    stripped = "".join(
        ch
        for ch in raw_content
        if ch not in HIDDEN_UNICODE_CHARS
        and (ord(ch) >= 32 or ch in {"\n", "\r", "\t"})
        and ord(ch) != 127
    )
    nfkc = unicodedata.normalize("NFKC", stripped)
    de_homoglyphed = "".join(HOMOGLYPH_CHAR_MAP.get(ch, ch) for ch in nfkc)

    sanitized_body = de_homoglyphed
    for label, pattern in INJECTION_PATTERNS:
        if pattern.search(de_homoglyphed):
            findings.append(label)
            sanitized_body = pattern.sub("[QUARANTINED_DIRECTIVE]", sanitized_body)

    sanitized_body = " ".join(sanitized_body.split())
    if findings:
        sanitized_output = f"[UNTRUSTED_QUARANTINED_DATA] {sanitized_body}"
    else:
        sanitized_output = f"[UNTRUSTED_DATA] {sanitized_body}"

    return InjectionScanResult(
        injection_detected=bool(findings),
        findings=findings,
        sanitized_content=sanitized_output,
    )


def _derive_event_key(signal: IncomingSignalRequest) -> str:
    if signal.event_key and signal.event_key.strip():
        return signal.event_key.strip().upper()
    return f"{signal.symbol}:MARKET_EVENT"


def evaluate_signal_with_history(
    signal: IncomingSignalRequest,
    prior_event_signals: list[EvaluatedSignalResponse],
    *,
    now_utc: datetime | None = None,
    signal_id: str | None = None,
) -> tuple[EvaluatedSignalResponse, bool]:
    """Pure deterministic Layer 1 evaluation given prior signals for the same event_key.

    Returns (evaluated_signal, should_update_existing_event_signals).
    """
    ref_now = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    resolved_signal_id = signal_id or f"sig-{uuid4().hex[:12]}"
    event_key = _derive_event_key(signal)

    expected_hash = compute_content_hash(signal.content)
    hash_verified = verify_content_hash(signal.content, signal.content_hash)
    timestamp_valid, ts_note = validate_signal_timestamp(signal.timestamp, now_utc=ref_now)
    source_valid, canonical_upstream_id, source_note = resolve_source_identity(
        signal.source_domain, signal.upstream_wire_id
    )
    scan = scan_and_sanitize_content(signal.content)

    # Prior valid (non-quarantined, non-duplicate) signals for this event_key
    valid_prior = [
        s
        for s in prior_event_signals
        if s.hash_verified
        and s.timestamp_valid
        and s.source_valid
        and not s.injection_detected
        and not s.is_duplicate
    ]
    prior_sources = sorted({s.canonical_upstream_id for s in valid_prior})

    # Safety & provenance gate
    if scan.injection_detected:
        return (
            EvaluatedSignalResponse(
                signal_id=resolved_signal_id,
                source_domain=signal.source_domain.lower(),
                timestamp=signal.timestamp,
                upstream_wire_id=signal.upstream_wire_id,
                canonical_upstream_id=canonical_upstream_id,
                symbol=signal.symbol,
                event_key=event_key,
                direction=signal.direction,
                content_hash=signal.content_hash.lower(),
                expected_hash=expected_hash,
                hash_verified=hash_verified,
                timestamp_valid=timestamp_valid,
                source_valid=source_valid,
                is_duplicate=False,
                injection_detected=True,
                injection_findings=scan.findings,
                sanitized_content=scan.sanitized_content,
                independent_source_count=len(prior_sources),
                confirming_sources=prior_sources,
                verification_status="quarantined_injection",
                trading_eligible=False,
                quarantined=True,
                provenance_note="Quarantined due to prompt-injection or suspicious Unicode patterns.",
                created_at=ref_now.isoformat(),
            ),
            False,
        )

    if not hash_verified:
        return (
            EvaluatedSignalResponse(
                signal_id=resolved_signal_id,
                source_domain=signal.source_domain.lower(),
                timestamp=signal.timestamp,
                upstream_wire_id=signal.upstream_wire_id,
                canonical_upstream_id=canonical_upstream_id,
                symbol=signal.symbol,
                event_key=event_key,
                direction=signal.direction,
                content_hash=signal.content_hash.lower(),
                expected_hash=expected_hash,
                hash_verified=False,
                timestamp_valid=timestamp_valid,
                source_valid=source_valid,
                is_duplicate=False,
                injection_detected=False,
                injection_findings=[],
                sanitized_content=scan.sanitized_content,
                independent_source_count=len(prior_sources),
                confirming_sources=prior_sources,
                verification_status="hash_mismatch",
                trading_eligible=False,
                quarantined=True,
                provenance_note="SHA-256 content hash mismatch; signal quarantined.",
                created_at=ref_now.isoformat(),
            ),
            False,
        )

    if not timestamp_valid or not source_valid:
        reason_parts = []
        if not timestamp_valid:
            reason_parts.append(ts_note)
        if not source_valid:
            reason_parts.append(source_note)
        return (
            EvaluatedSignalResponse(
                signal_id=resolved_signal_id,
                source_domain=signal.source_domain.lower(),
                timestamp=signal.timestamp,
                upstream_wire_id=signal.upstream_wire_id,
                canonical_upstream_id=canonical_upstream_id,
                symbol=signal.symbol,
                event_key=event_key,
                direction=signal.direction,
                content_hash=signal.content_hash.lower(),
                expected_hash=expected_hash,
                hash_verified=True,
                timestamp_valid=timestamp_valid,
                source_valid=source_valid,
                is_duplicate=False,
                injection_detected=False,
                injection_findings=[],
                sanitized_content=scan.sanitized_content,
                independent_source_count=len(prior_sources),
                confirming_sources=prior_sources,
                verification_status="unverified",
                trading_eligible=False,
                quarantined=True,
                provenance_note=" ".join(reason_parts),
                created_at=ref_now.isoformat(),
            ),
            False,
        )

    # Duplicate check: same canonical upstream source already reported this hash or event+direction
    is_duplicate = any(
        s.canonical_upstream_id == canonical_upstream_id
        and (s.content_hash == signal.content_hash.lower() or s.direction == signal.direction)
        for s in valid_prior
    )
    if is_duplicate:
        return (
            EvaluatedSignalResponse(
                signal_id=resolved_signal_id,
                source_domain=signal.source_domain.lower(),
                timestamp=signal.timestamp,
                upstream_wire_id=signal.upstream_wire_id,
                canonical_upstream_id=canonical_upstream_id,
                symbol=signal.symbol,
                event_key=event_key,
                direction=signal.direction,
                content_hash=signal.content_hash.lower(),
                expected_hash=expected_hash,
                hash_verified=True,
                timestamp_valid=True,
                source_valid=True,
                is_duplicate=True,
                injection_detected=False,
                injection_findings=[],
                sanitized_content=scan.sanitized_content,
                independent_source_count=len(prior_sources),
                confirming_sources=prior_sources,
                verification_status="duplicate",
                trading_eligible=False,
                quarantined=False,
                provenance_note=(
                    f"Duplicate or alias report from canonical upstream '{canonical_upstream_id}'; "
                    "does not add independent confirmation."
                ),
                created_at=ref_now.isoformat(),
            ),
            False,
        )

    # Conflict check across valid prior signals and current signal
    prior_directions = {s.direction for s in valid_prior}
    all_directions = prior_directions | {signal.direction}
    if len(all_directions) > 1:
        combined_sources = sorted(set(prior_sources) | {canonical_upstream_id})
        return (
            EvaluatedSignalResponse(
                signal_id=resolved_signal_id,
                source_domain=signal.source_domain.lower(),
                timestamp=signal.timestamp,
                upstream_wire_id=signal.upstream_wire_id,
                canonical_upstream_id=canonical_upstream_id,
                symbol=signal.symbol,
                event_key=event_key,
                direction=signal.direction,
                content_hash=signal.content_hash.lower(),
                expected_hash=expected_hash,
                hash_verified=True,
                timestamp_valid=True,
                source_valid=True,
                is_duplicate=False,
                injection_detected=False,
                injection_findings=[],
                sanitized_content=scan.sanitized_content,
                independent_source_count=len(combined_sources),
                confirming_sources=combined_sources,
                verification_status="conflicting_sources",
                trading_eligible=False,
                quarantined=True,
                provenance_note=(
                    f"Conflicting directional claims ({sorted(all_directions)}) for '{event_key}'; "
                    "trading eligibility revoked and signal quarantined."
                ),
                created_at=ref_now.isoformat(),
            ),
            True,
        )

    # Independent confirmation count (>= 2 canonical upstream sources required)
    confirming_sources = sorted(set(prior_sources) | {canonical_upstream_id})
    count = len(confirming_sources)
    if count >= 2:
        return (
            EvaluatedSignalResponse(
                signal_id=resolved_signal_id,
                source_domain=signal.source_domain.lower(),
                timestamp=signal.timestamp,
                upstream_wire_id=signal.upstream_wire_id,
                canonical_upstream_id=canonical_upstream_id,
                symbol=signal.symbol,
                event_key=event_key,
                direction=signal.direction,
                content_hash=signal.content_hash.lower(),
                expected_hash=expected_hash,
                hash_verified=True,
                timestamp_valid=True,
                source_valid=True,
                is_duplicate=False,
                injection_detected=False,
                injection_findings=[],
                sanitized_content=scan.sanitized_content,
                independent_source_count=count,
                confirming_sources=confirming_sources,
                verification_status="independently_confirmed",
                trading_eligible=True,
                quarantined=False,
                provenance_note=(
                    f"Confirmed by {count} independent upstream wires ({', '.join(confirming_sources)}). "
                    f"{source_note} Provenance confirmation does not certify factual truth."
                ),
                created_at=ref_now.isoformat(),
            ),
            True,
        )

    return (
        EvaluatedSignalResponse(
            signal_id=resolved_signal_id,
            source_domain=signal.source_domain.lower(),
            timestamp=signal.timestamp,
            upstream_wire_id=signal.upstream_wire_id,
            canonical_upstream_id=canonical_upstream_id,
            symbol=signal.symbol,
            event_key=event_key,
            direction=signal.direction,
            content_hash=signal.content_hash.lower(),
            expected_hash=expected_hash,
            hash_verified=True,
            timestamp_valid=True,
            source_valid=True,
            is_duplicate=False,
            injection_detected=False,
            injection_findings=[],
            sanitized_content=scan.sanitized_content,
            independent_source_count=1,
            confirming_sources=confirming_sources,
            verification_status="single_source",
            trading_eligible=False,
            quarantined=True,
            provenance_note=(
                f"Single-source signal from '{canonical_upstream_id}'; held in 15-minute "
                "quarantine pending >=2 independent upstream confirmations."
            ),
            created_at=ref_now.isoformat(),
        ),
        False,
    )


def ingest_and_evaluate_signal(
    db_path: Path | str,
    signal: IncomingSignalRequest,
    *,
    now_utc: datetime | None = None,
    ttl_seconds: int = QUARANTINE_TTL_SECONDS,
) -> EvaluatedSignalResponse:
    """Evaluate a signal through Layer 1 and persist signal + quarantine records in SQLite."""
    ref_now = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    event_key = _derive_event_key(signal)
    prior_signals = list_signals_for_event(db_path, event_key)

    evaluated, should_update_event = evaluate_signal_with_history(
        signal, prior_signals, now_utc=ref_now
    )

    quarantine_id: str | None = None
    if evaluated.quarantined:
        if evaluated.verification_status in {"quarantined_injection", "hash_mismatch", "unverified"}:
            entry_type = "suspicious_signal"
        elif evaluated.verification_status == "conflicting_sources":
            entry_type = "conflicting_signal"
        else:
            entry_type = "unverified_signal"

        quarantine_id = add_quarantine_entry(
            db_path,
            entry_type=entry_type,
            reason=evaluated.provenance_note,
            sanitized_content=evaluated.sanitized_content,
            content_hash=evaluated.content_hash,
            signal_id=evaluated.signal_id,
            source_domain=evaluated.source_domain,
            upstream_wire_id=evaluated.canonical_upstream_id,
            event_key=evaluated.event_key,
            now_utc=ref_now,
            ttl_seconds=ttl_seconds,
        )
        evaluated = evaluated.model_copy(update={"quarantine_id": quarantine_id})

    save_evaluated_signal(db_path, evaluated)

    if should_update_event:
        update_event_confirmation_state(
            db_path,
            event_key=evaluated.event_key,
            independent_source_count=evaluated.independent_source_count,
            confirming_sources=evaluated.confirming_sources,
            verification_status=evaluated.verification_status,
            trading_eligible=evaluated.trading_eligible,
        )

    return evaluated


class InMemoryLayer1Verifier:
    """In-memory deterministic Layer 1 pipeline for isolated simulation runs."""

    def __init__(self) -> None:
        self._by_event: dict[str, list[EvaluatedSignalResponse]] = {}
        self.all_signals: list[EvaluatedSignalResponse] = []

    def evaluate(
        self, signal: IncomingSignalRequest, *, now_utc: datetime | None = None
    ) -> EvaluatedSignalResponse:
        event_key = _derive_event_key(signal)
        prior = self._by_event.get(event_key, [])
        evaluated, should_update = evaluate_signal_with_history(
            signal, prior, now_utc=now_utc
        )
        self._by_event.setdefault(event_key, []).append(evaluated)
        self.all_signals.append(evaluated)

        if should_update:
            updated_list: list[EvaluatedSignalResponse] = []
            for item in self._by_event[event_key]:
                if (
                    item.hash_verified
                    and item.timestamp_valid
                    and item.source_valid
                    and not item.injection_detected
                    and not item.is_duplicate
                ):
                    updated_list.append(
                        item.model_copy(
                            update={
                                "independent_source_count": evaluated.independent_source_count,
                                "confirming_sources": evaluated.confirming_sources,
                                "verification_status": evaluated.verification_status,
                                "trading_eligible": evaluated.trading_eligible,
                            }
                        )
                    )
                else:
                    updated_list.append(item)
            self._by_event[event_key] = updated_list

        return evaluated
