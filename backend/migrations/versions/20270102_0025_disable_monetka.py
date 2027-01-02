"""Выключение Монетки до подтверждения источника цен."""

from alembic import op

revision = "20270102_0025"
down_revision = "20261228_0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Не удаляем адреса и связанные записи, чтобы сохранить их для будущих проверок.
    op.execute("UPDATE stores SET is_active = 0 WHERE code = 'monetka'")


def downgrade() -> None:
    # Откат не включает сеть: часть баз уже имела выключенную Монетку.
    pass
