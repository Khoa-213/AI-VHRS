"""One product photo is enough (owner 2026-12-24): BR-21 asked for two, an overall view and a close-up.

`fn_photo_uploaded_guard` lets an order move to PHOTO_UPLOADED with at least one live photo of any kind; every live photo must
still have passed QC. No table and no row is touched. The older server, which still asks for two photos, works with it.

Rollback: `alembic downgrade 0048` (puts the two-photo check back; orders already handed over are not checked again).

Revision ID: 0049
Revises: 0048
"""
from alembic import op

revision = "0049"
down_revision = "0048"
branch_labels = None
depends_on = None

ONE_PHOTO = r"""
CREATE OR REPLACE FUNCTION fn_photo_uploaded_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v_job bigint;
BEGIN
  IF NEW.production_status = 'PHOTO_UPLOADED' AND OLD.production_status IS DISTINCT FROM 'PHOTO_UPLOADED' THEN
    SELECT id INTO v_job FROM production_jobs
     WHERE order_id = NEW.id AND status IN ('WRITTEN','PHOTO_UPLOADED')
     ORDER BY created_at DESC LIMIT 1;
    IF v_job IS NULL
       OR NOT EXISTS (SELECT 1 FROM product_photos WHERE job_id = v_job AND deleted_at IS NULL)
       OR EXISTS (SELECT 1 FROM product_photos WHERE job_id = v_job AND deleted_at IS NULL
                    AND qc_result IS DISTINCT FROM 'PASS') THEN
      RAISE EXCEPTION 'Cần ≥ 1 ảnh và QC đạt trước PHOTO_UPLOADED (BR-21)' USING ERRCODE = 'P0409';
    END IF;
  END IF;
  RETURN NEW;
END $$
"""

# As in 0002.
TWO_PHOTOS = r"""
CREATE OR REPLACE FUNCTION fn_photo_uploaded_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v_job bigint;
BEGIN
  IF NEW.production_status = 'PHOTO_UPLOADED' AND OLD.production_status IS DISTINCT FROM 'PHOTO_UPLOADED' THEN
    SELECT id INTO v_job FROM production_jobs
     WHERE order_id = NEW.id AND status IN ('WRITTEN','PHOTO_UPLOADED')
     ORDER BY created_at DESC LIMIT 1;
    IF v_job IS NULL
       OR (SELECT count(*) FROM product_photos WHERE job_id = v_job AND deleted_at IS NULL) < 2
       OR NOT EXISTS (SELECT 1 FROM product_photos WHERE job_id = v_job AND kind = 'OVERALL'  AND deleted_at IS NULL)
       OR NOT EXISTS (SELECT 1 FROM product_photos WHERE job_id = v_job AND kind = 'CLOSE_UP' AND deleted_at IS NULL)
       OR EXISTS (SELECT 1 FROM product_photos WHERE job_id = v_job AND deleted_at IS NULL
                    AND qc_result IS DISTINCT FROM 'PASS') THEN
      RAISE EXCEPTION 'Cần ≥ 2 ảnh (toàn cảnh + cận cảnh) và QC đạt trước PHOTO_UPLOADED (BR-21)' USING ERRCODE = 'P0409';
    END IF;
  END IF;
  RETURN NEW;
END $$
"""


def upgrade() -> None:
    op.get_bind().exec_driver_sql(ONE_PHOTO)


def downgrade() -> None:
    op.get_bind().exec_driver_sql(TWO_PHOTOS)
