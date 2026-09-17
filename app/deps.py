from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import SessionLocal, get_db
from app.services.bedrock_client import ConverseClient, get_bedrock_client
from app.services.pricing import PricingService, SqlAlchemyPriceCacheStore

SettingsDep = Annotated[Settings, Depends(get_settings)]
DbSession = Annotated[Session, Depends(get_db)]


def get_bedrock_client_dep(settings: SettingsDep) -> ConverseClient:
    return get_bedrock_client(settings)


def get_pricing_service_dep(settings: SettingsDep) -> PricingService:
    return PricingService(
        store=SqlAlchemyPriceCacheStore(SessionLocal),
        ttl_seconds=settings.pricing_cache_ttl_seconds,
    )


BedrockClientDep = Annotated[ConverseClient, Depends(get_bedrock_client_dep)]
PricingServiceDep = Annotated[PricingService, Depends(get_pricing_service_dep)]
