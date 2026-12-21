"""Photos of real orders written by the robot on the home page, with the customer's consent (owner request 2026-12-07).

Until now a showcase post was only an image the Staff uploaded themselves. Now the Staff may also pick a QC-passed photo of
the written product of an accepted order, but only when that order's customer said yes to it:

* `orders.showcase_consent BOOLEAN` (null = not asked yet, true = may be shown on the home page, false = no) and
  `orders.showcase_consent_at TIMESTAMPTZ` (when the customer last answered). Existing orders stay null: nothing of theirs
  is shown until the customer says yes.
* `showcase_posts.order_id BIGINT REFERENCES orders ON DELETE CASCADE`: the order the picture comes from (null = an image
  the Staff uploaded, as before). When the customer takes the consent back, every post of that order is hidden and the
  public list never shows a post of an order without consent.
* `showcase_posts.source_photo_id BIGINT REFERENCES product_photos ON DELETE SET NULL`: the product photo it was copied
  from. The post keeps its own copy of the image (EXIF removed) under `showcase/`, so the 90-day purge of customer photos
  (BR-23) does not empty it.

Additive. Rollback: `alembic downgrade 0043` (drops the four columns and the index).

Revision ID: 0044
Revises: 0043
"""
from alembic import op

revision = "0044"
down_revision = "0043"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE orders ADD COLUMN IF NOT EXISTS showcase_consent BOOLEAN")
    op.execute("ALTER TABLE orders ADD COLUMN IF NOT EXISTS showcase_consent_at TIMESTAMPTZ")
    op.execute("COMMENT ON COLUMN orders.showcase_consent IS 'Customer allows photos of the written product on the home "
               "page: null = not asked, true = yes, false = no'")
    op.execute("ALTER TABLE showcase_posts ADD COLUMN IF NOT EXISTS order_id BIGINT "
               "REFERENCES orders(id) ON DELETE CASCADE")
    op.execute("ALTER TABLE showcase_posts ADD COLUMN IF NOT EXISTS source_photo_id BIGINT "
               "REFERENCES product_photos(id) ON DELETE SET NULL")
    op.execute("CREATE INDEX IF NOT EXISTS ix_showcase_posts_order ON showcase_posts (order_id) WHERE order_id IS NOT NULL")
    op.execute("COMMENT ON COLUMN showcase_posts.order_id IS 'Order the picture comes from (null = image uploaded by the "
               "Staff); shown only while orders.showcase_consent is true'")
    op.execute("COMMENT ON COLUMN showcase_posts.source_photo_id IS 'Product photo the picture was copied from'")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_showcase_posts_order")
    op.execute("ALTER TABLE showcase_posts DROP COLUMN IF EXISTS source_photo_id")
    op.execute("ALTER TABLE showcase_posts DROP COLUMN IF EXISTS order_id")
    op.execute("ALTER TABLE orders DROP COLUMN IF EXISTS showcase_consent_at")
    op.execute("ALTER TABLE orders DROP COLUMN IF EXISTS showcase_consent")
