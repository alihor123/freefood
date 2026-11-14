import logging
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.auth.models import User
from app.auth.schemas import (
    AccessRefreshDTO,
    NeedsRegistrationDTO,
    RegistrationRequest,
    TelegramAuthRequest,
    VKAuthRequest,
    UserSettingsUpdate,
    UserDTO,
    VKLayoutDiagnostics,
)
from app.auth.service import (
    complete_registration,
    login_test_user,
    login_with_telegram,
    login_with_vk,
    refresh_tokens,
)
from app.auth.tokens import security
from app.config import settings
from app.database import get_db


auth_router = APIRouter(prefix="/auth", tags=["Auth"])
logger = logging.getLogger(__name__)


def _set_auth_cookies(tokens: AccessRefreshDTO, response: Response) -> None:
    security.set_access_cookies(
        tokens.access_token, response, max_age=settings.JWT_ACCESS_TTL_MINUTES * 60
    )
    security.set_refresh_cookies(
        tokens.refresh_token,
        response,
        max_age=settings.JWT_REFRESH_TTL_DAYS * 24 * 60 * 60,
    )


@auth_router.post(
    "/telegram",
    response_model=AccessRefreshDTO | NeedsRegistrationDTO,
    responses={202: {"model": NeedsRegistrationDTO}},
)
async def telegram_auth(
    body: TelegramAuthRequest,
    response: Response,
    x_device_id: UUID = Header(),
    db: AsyncSession = Depends(get_db),
) -> AccessRefreshDTO | NeedsRegistrationDTO:
    """Проверяет Telegram и запрашивает регистрацию для нового профиля."""
    result = await login_with_telegram(body.init_data, str(x_device_id), db)
    if isinstance(result, NeedsRegistrationDTO):
        response.status_code = 202
        return result
    _set_auth_cookies(result, response)
    return result


@auth_router.post(
    "/vk",
    response_model=AccessRefreshDTO | NeedsRegistrationDTO,
    responses={202: {"model": NeedsRegistrationDTO}},
)
async def vk_auth(
    body: VKAuthRequest,
    response: Response,
    x_device_id: UUID = Header(),
    db: AsyncSession = Depends(get_db),
) -> AccessRefreshDTO | NeedsRegistrationDTO:
    """Проверяет подписанные параметры запуска VK Mini App."""
    result = await login_with_vk(body.init_data, str(x_device_id), db)
    if isinstance(result, NeedsRegistrationDTO):
        response.status_code = 202
        return result
    _set_auth_cookies(result, response)
    return result


@auth_router.post("/register", response_model=AccessRefreshDTO)
async def register(
    body: RegistrationRequest,
    response: Response,
    x_device_id: UUID = Header(),
    db: AsyncSession = Depends(get_db),
) -> AccessRefreshDTO:
    """Завершает регистрацию пользователя из подписанных данных Telegram."""
    tokens = await complete_registration(body, str(x_device_id), db)
    _set_auth_cookies(tokens, response)
    return tokens


@auth_router.post("/test-login", response_model=AccessRefreshDTO)
async def test_login(
    response: Response,
    x_device_id: UUID = Header(),
    db: AsyncSession = Depends(get_db),
) -> AccessRefreshDTO:
    """Временный вход без Telegram, доступен только с TEST_LOGIN_ENABLED."""
    if not settings.TEST_LOGIN_ENABLED:
        raise HTTPException(status_code=404, detail="Not Found")
    tokens = await login_test_user(str(x_device_id), db)
    _set_auth_cookies(tokens, response)
    return tokens


@auth_router.post("/refresh", response_model=AccessRefreshDTO)
async def refresh(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> AccessRefreshDTO:
    """Обновляет пару по JSON-токену или refresh cookie."""
    token = await security.get_refresh_token_from_request(request)
    tokens = await refresh_tokens(token, db)
    _set_auth_cookies(tokens, response)
    return tokens


@auth_router.get("/me", response_model=UserDTO)
async def me(user: User = Depends(get_current_user)) -> User:
    """Возвращает профиль текущей сессии."""
    return user


@auth_router.post("/vk-layout-diagnostics", status_code=204)
async def vk_layout_diagnostics(
    body: VKLayoutDiagnostics,
    user: User = Depends(get_current_user),
) -> Response:
    """Принимает временные числовые замеры нижнего края интерфейса VK."""
    if user.platform != "vk" or user.external_id != 479080588:
        raise HTTPException(status_code=403, detail="Недоступно")
    logger.info("VK_LAYOUT %s", body.model_dump_json())
    return Response(status_code=204)


@auth_router.get("/avatar")
async def avatar(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Возвращает аватар текущего пользователя, если он есть."""
    if user.avatar_content_type is None:
        raise HTTPException(status_code=404, detail="Аватар не найден")
    await db.refresh(user, ["avatar_bytes"])
    if user.avatar_bytes is None:
        raise HTTPException(status_code=404, detail="Аватар не найден")
    return Response(
        content=user.avatar_bytes,
        media_type=user.avatar_content_type,
        headers={
            "Cache-Control": "private, no-store",
            "Content-Security-Policy": "sandbox; default-src 'none'; style-src 'unsafe-inline'",
            "X-Content-Type-Options": "nosniff",
        },
    )


@auth_router.patch("/me", response_model=UserDTO)
async def update_me(
    body: UserSettingsUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Обновляет настройки текущего пользователя."""
    user.notifications_enabled = body.notifications_enabled
    await db.commit()
    await db.refresh(user)
    return user
