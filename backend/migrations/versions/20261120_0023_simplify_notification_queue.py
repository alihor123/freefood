"""Оставляет в очереди уведомлений только pending и sent."""

import sqlalchemy as sa
from alembic import op


revision = "20261120_0023"
down_revision = "20261115_0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Не показываем в приложении отменённые и окончательно недоставленные события.
    """Применяет изменения этой миграции."""
    op.execute("DELETE FROM notifications WHERE status IN ('failed', 'cancelled')")
    # Незавершённую отправку возвращаем в очередь, сохраняя назначенное время повтора.
    op.execute("UPDATE notifications SET status = 'pending' WHERE status = 'sending'")
    op.execute(
        "UPDATE notifications SET next_attempt_at = created_at "
        "WHERE status = 'pending' AND next_attempt_at IS NULL"
    )
    with op.batch_alter_table("notifications") as batch:
        batch.drop_column("claimed_at")


def downgrade() -> None:
    # Возвращаем прежнюю схему. Удалённые события остаются в резервной копии БД.
    """Откатывает изменения этой миграции."""
    op.add_column("notifications", sa.Column("claimed_at", sa.DateTime(), nullable=True))
