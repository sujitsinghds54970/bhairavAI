"""Schedule deletion of stale free public and member conversations.

Revision ID: f28a7c913d6e
Revises: d8b31e6a904f
"""

from collections.abc import Sequence

from alembic import op

revision: str = "f28a7c913d6e"
down_revision: str | None = "d8b31e6a904f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_RETENTION_JOB = """
DELETE FROM conversations AS c
USING users AS u
WHERE c.user_id = u.id
  AND c.tenant_id = u.tenant_id
  AND u.role IN ('PUBLIC'::user_role, 'MEMBER'::user_role)
  AND GREATEST(c.last_message_at, c.updated_at) < NOW() - INTERVAL '20 days'
  AND COALESCE(
      (
          SELECT lower(s.plan)
          FROM stripe_subscriptions AS s
          WHERE s.user_id = u.id
            AND s.tenant_id = u.tenant_id
      ),
      'free'
  ) = 'free'
"""


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_cron")
    op.execute(
        f"""
        DO $$
        BEGIN
            PERFORM cron.unschedule(jobid)
            FROM cron.job
            WHERE jobname = 'delete-stale-chats';

            PERFORM cron.schedule(
                'delete-stale-chats',
                '0 2 * * *',
                $job${_RETENTION_JOB}$job$
            );
        END
        $$;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            PERFORM cron.unschedule(jobid)
            FROM cron.job
            WHERE jobname = 'delete-stale-chats';
        END
        $$;
        """
    )
