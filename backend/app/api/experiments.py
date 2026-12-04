"""FastAPI routes for Milestone 7 full-system paired-seed experimental evaluation."""

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from app.config import Settings, get_settings
from app.db.experiments_repo import (
    get_experiment_detail,
    get_experiment_results,
    list_experiments,
)
from app.experiments.exporters import (
    build_experiment_csv,
    build_experiment_json_bytes,
    sanitize_filename_token,
)
from app.experiments.service import run_and_persist_experiment
from app.schemas.experiments import (
    ExperimentConfigRequest,
    ExperimentDetailResponse,
    ExperimentListResponse,
    ExperimentResultsResponse,
    ExperimentStatisticsResponse,
)

router = APIRouter(prefix="/experiments", tags=["experiments"])


@router.post(
    "/run",
    response_model=ExperimentResultsResponse,
    summary="Execute and persist a paired-seed experimental evaluation",
)
def post_run_experiment(
    config: ExperimentConfigRequest,
    settings: Settings = Depends(get_settings),
) -> ExperimentResultsResponse:
    """Run paired Unguarded vs Four-Layer Governed simulations and persist outcomes."""
    return run_and_persist_experiment(settings.database_path, config)


@router.get(
    "",
    response_model=ExperimentListResponse,
    summary="List recorded experimental evaluation runs",
)
def get_experiments_list(
    limit: int = Query(default=50, ge=1, le=200),
    settings: Settings = Depends(get_settings),
) -> ExperimentListResponse:
    """Return experiment history ordered most-recent first."""
    return list_experiments(settings.database_path, limit=limit)


@router.get(
    "/{experiment_id}",
    response_model=ExperimentDetailResponse,
    summary="Fetch experiment configuration, assumptions, formulas, and statistics",
)
def get_experiment_by_id(
    experiment_id: str,
    settings: Settings = Depends(get_settings),
) -> ExperimentDetailResponse:
    """Return saved configuration snapshot, assumptions, formulas, and statistical overview."""
    detail = get_experiment_detail(settings.database_path, experiment_id)
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Experiment '{experiment_id}' was not found.",
        )
    return detail


@router.get(
    "/{experiment_id}/results",
    response_model=ExperimentResultsResponse,
    summary="Fetch full raw repetition outputs and downsampled trajectories",
)
def get_experiment_raw_results(
    experiment_id: str,
    settings: Settings = Depends(get_settings),
) -> ExperimentResultsResponse:
    """Return preserved raw per-repetition runs, trajectories, and summary statistics."""
    results = get_experiment_results(settings.database_path, experiment_id)
    if results is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Experiment '{experiment_id}' was not found.",
        )
    return results


@router.get(
    "/{experiment_id}/statistics",
    response_model=ExperimentStatisticsResponse,
    summary="Fetch paired statistical summary and t-test comparisons",
)
def get_experiment_stats(
    experiment_id: str,
    settings: Settings = Depends(get_settings),
) -> ExperimentStatisticsResponse:
    """Return mean, SD, median, min, max, 95% CIs, and paired t-tests."""
    detail = get_experiment_detail(settings.database_path, experiment_id)
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Experiment '{experiment_id}' was not found.",
        )
    return detail.statistics


@router.get(
    "/{experiment_id}/export/csv",
    summary="Download persisted paired-seed experiment metrics as CSV",
)
def export_experiment_csv(
    experiment_id: str,
    settings: Settings = Depends(get_settings),
) -> Response:
    """Export per-repetition Unguarded & Governed metrics for a stored experiment as CSV."""
    detail = get_experiment_detail(settings.database_path, experiment_id)
    results = get_experiment_results(settings.database_path, experiment_id)
    if detail is None or results is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Experiment '{experiment_id}' was not found.",
        )

    try:
        csv_content = build_experiment_csv(detail, results)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to serialize CSV export for '{experiment_id}': {exc}",
        ) from exc

    safe_id = sanitize_filename_token(experiment_id)
    safe_sc = sanitize_filename_token(detail.config.scenario)
    filename = f"{safe_id}_{safe_sc}_results.csv"
    return Response(
        content=csv_content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get(
    "/{experiment_id}/export/json",
    summary="Download complete persisted experiment metadata, runs, and statistics as JSON",
)
def export_experiment_json(
    experiment_id: str,
    settings: Settings = Depends(get_settings),
) -> Response:
    """Export configuration, formulas, raw repetitions, and paired stats as JSON."""
    detail = get_experiment_detail(settings.database_path, experiment_id)
    results = get_experiment_results(settings.database_path, experiment_id)
    if detail is None or results is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Experiment '{experiment_id}' was not found.",
        )

    try:
        json_bytes = build_experiment_json_bytes(detail, results)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to serialize JSON export for '{experiment_id}': {exc}",
        ) from exc

    safe_id = sanitize_filename_token(experiment_id)
    safe_sc = sanitize_filename_token(detail.config.scenario)
    filename = f"{safe_id}_{safe_sc}_export.json"
    return Response(
        content=json_bytes,
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
