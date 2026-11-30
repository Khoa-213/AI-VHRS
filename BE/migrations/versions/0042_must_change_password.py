"""An account whose password someone else chose must change it at its first sign-in (owner request 2026-11-30).

The Admin no longer has to type a first password for a new staff account: the system makes a readable one (Vhrs-482731),
shows it to the Admin once, and the person changes it when signing in for the first time. Until then the account can only
change its password, read its own profile and sign out (api/deps.py). The same holds after the Admin sets a new password
for an account. Changing the password, or resetting it by e-mail / SMS, clears the flag.

* `accounts.must_change_password BOOLEAN NOT NULL DEFAULT false`: every existing account keeps working as before.

Additive. Rollback: `alembic downgrade 0041` (drops the column).

Revision ID: 0042
Revises: 0041
"""
from alembic import op

revision = "0042"
down_revision = "0041"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE accounts ADD COLUMN IF NOT EXISTS must_change_password BOOLEAN NOT NULL DEFAULT false")
    op.execute("COMMENT ON COLUMN accounts.must_change_password IS 'The password was chosen by someone else (Admin): "
               "only a password change, the own profile and signing out until it is changed'")


def downgrade() -> None:
    op.execute("ALTER TABLE accounts DROP COLUMN IF EXISTS must_change_password")
