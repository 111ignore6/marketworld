"""Optional read-only local participant information adapter, not a run gateway."""
from secrets import compare_digest
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from marketworld.scenarios.public_catalog import MAX_PAGE, PublicInformationCatalog, RecordKind


def create_information_app(
    catalog: PublicInformationCatalog, *, participant_observation_token: str,
) -> FastAPI:
    """The operator supplies a run-specific observation credential.

    Bind only on loopback unless covered by a separate authenticated transport.
    No publishing, administrative endpoints, or shared live gateway integration.
    """
    if (
        not 32 <= len(participant_observation_token) <= 128
        or not participant_observation_token.isascii()
        or any(c.isspace() for c in participant_observation_token)
    ):
        raise ValueError("invalid participant observation credential")
    app = FastAPI(title="Economic public information", openapi_url=None)
    bearer = HTTPBearer(auto_error=False)

    def authenticate(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ) -> None:
        if (
            credentials is None or not 32 <= len(credentials.credentials) <= 128
            or not credentials.credentials.isascii()
            or not compare_digest(credentials.credentials, participant_observation_token)
        ):
            raise HTTPException(
                status_code=401, detail="participant observation credential required",
                headers={"WWW-Authenticate": "Bearer"},
            )

    @app.get("/api/v1/economic-information", dependencies=[Depends(authenticate)])
    def query(
        request: Request, response: Response,
        after: Annotated[int, Query(ge=0)] = 0,
        through: Annotated[int | None, Query(ge=0)] = None,
        limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 64,
        kind: RecordKind | None = None,
        symbol: Annotated[str | None, Query(max_length=128)] = None,
        industry: Annotated[str | None, Query(max_length=32)] = None,
        from_day: Annotated[int | None, Query(ge=-120, le=59)] = None,
        to_day: Annotated[int | None, Query(ge=-120, le=59)] = None,
    ) -> dict[str, Any]:
        allowed = {"after", "through", "limit", "kind", "symbol", "industry", "from_day", "to_day"}
        keys = [key for key, _ in request.query_params.multi_items()]
        if not set(keys) <= allowed or len(keys) != len(set(keys)):
            raise HTTPException(status_code=400, detail="unknown or duplicate query filter")
        response.headers["Cache-Control"] = "no-store"
        try:
            return catalog.query(after=after, through=through, limit=limit, kind=kind,
                                 symbol=symbol, industry=industry, from_day=from_day, to_day=to_day)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return app
