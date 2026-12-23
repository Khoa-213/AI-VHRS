-- =====================================================================================================================
-- AI-VHRS (Xuong Net Viet) - full database script for PostgreSQL 15+ (Supabase uses 17).
-- Revision 0048 (alembic head), generated 2026-12-23 by scripts/build_database_script.py. DO NOT EDIT BY HAND:
-- change the database with an Alembic migration, then rebuild this file.
--
-- What it contains
--   1. the schema: extension, enum types, tables, constraints, indexes, functions, triggers, row-level security (all of the
--      baseline schema and every migration up to 0048);
--   2. the `alembic_version` row, so the application's migrations see this database as already at 0048;
--   3. reference data: the 5 roles, the demo accounts (password ChangeMe@123: CHANGE IT before any real use), the first price list,
--      the pen types, the default system settings and the robot alert catalogue.
-- It does NOT contain the catalogue and policy text that `scripts/seed_workshop_data.py` loads (papers, inks, templates, the
-- privacy policy, which order types are enabled): run that script afterwards for a working demo.
--
-- How to run (an EMPTY database):   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f database/AI-VHRS_database_full.sql
-- On Supabase: run it in the SQL editor of an empty project (the `anon`/`authenticated` lock-down at the end applies there).
-- =====================================================================================================================

-- =====================================================================================================================
-- 1. Schema (pg_dump --schema-only of the migrated database)
-- =====================================================================================================================
--
-- PostgreSQL database dump
--

-- Dumped from database version 18.1
-- Dumped by pg_dump version 18.1

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: btree_gist; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS btree_gist WITH SCHEMA public;

--
-- Name: EXTENSION btree_gist; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION btree_gist IS 'support for indexing common datatypes in GiST';

--
-- Name: pgcrypto; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA public;

--
-- Name: EXTENSION pgcrypto; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION pgcrypto IS 'cryptographic functions';

--
-- Name: account_status; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.account_status AS ENUM (
    'ACTIVE',
    'LOCKED',
    'DISABLED'
);

--
-- Name: adjustment_status; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.adjustment_status AS ENUM (
    'NONE',
    'WITHIN_THRESHOLD',
    'PENDING_MANAGER',
    'APPROVED',
    'REJECTED'
);

--
-- Name: carrier; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.carrier AS ENUM (
    'GHN',
    'GHTK'
);

--
-- Name: complexity_level; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.complexity_level AS ENUM (
    'SIMPLE',
    'MEDIUM',
    'COMPLEX'
);

--
-- Name: delivery_method; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.delivery_method AS ENUM (
    'DELIVERY',
    'PICKUP'
);

--
-- Name: incident_type; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.incident_type AS ENUM (
    'ROBOT',
    'MATERIAL',
    'FORCE_MODULE',
    'OTHER'
);

--
-- Name: job_event_type; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.job_event_type AS ENUM (
    'DOWNLOADED',
    'HASH_MISMATCH',
    'CALIBRATED',
    'SIMULATED',
    'START',
    'PROGRESS',
    'PAUSE',
    'RESUME',
    'ESTOP',
    'OVER_FORCE',
    'STROKE_LOST',
    'SENSOR_LOST',
    'INCIDENT',
    'WRITTEN',
    'FORCE_SUMMARY'
);

--
-- Name: job_status; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.job_status AS ENUM (
    'SCHEDULED',
    'PREPARING',
    'WRITING',
    'PAUSED',
    'WRITTEN',
    'PHOTO_UPLOADED',
    'DONE',
    'FAILED',
    'REWRITE_REQUIRED',
    'CANCELLED'
);

--
-- Name: notification_channel; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.notification_channel AS ENUM (
    'EMAIL',
    'IN_APP'
);

--
-- Name: notification_type; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.notification_type AS ENUM (
    'ORDER_ACCEPTED',
    'ORDER_REJECTED',
    'NEED_INFO',
    'ORDER_STATUS_CHANGED',
    'PRODUCTION_STATUS_CHANGED',
    'SKETCH_READY',
    'QUOTATION_AVAILABLE',
    'QUOTATION_EXPIRED',
    'ETA_POSTPONED',
    'NEW_MESSAGE',
    'PRODUCT_COMPLETED',
    'DELIVERING',
    'PAYMENT',
    'SYSTEM'
);

--
-- Name: order_input_kind; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.order_input_kind AS ENUM (
    'ORIGINAL_IMAGE',
    'HANDWRITING_SAMPLE',
    'TEXT_CONTENT',
    'CANVAS'
);

--
-- Name: order_status; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.order_status AS ENUM (
    'DRAFT',
    'SUBMITTED',
    'NEED_INFO',
    'REJECTED',
    'ACCEPTED',
    'AWAITING_PRIVACY',
    'QUOTED',
    'AWAITING_DEPOSIT',
    'CONFIRMED',
    'AWAITING_ACCEPTANCE',
    'AWAITING_FINAL_PAYMENT',
    'READY_TO_DELIVER',
    'DELIVERING',
    'COMPLETED',
    'CANCELLED'
);

--
-- Name: order_type; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.order_type AS ENUM (
    'OT1_COPY_RESTORE',
    'OT2_LEARNED_STYLE',
    'OT3_TEMPLATE'
);

--
-- Name: paper_orientation; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.paper_orientation AS ENUM (
    'PORTRAIT',
    'LANDSCAPE'
);

--
-- Name: paper_size; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.paper_size AS ENUM (
    'A6',
    'A5',
    'A4',
    'A7',
    'A8',
    'B5',
    'B6',
    'DL',
    'SQ150'
);

--
-- Name: paper_surface; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.paper_surface AS ENUM (
    'PLAIN',
    'ART',
    'GLOSSY',
    'COATED',
    'CARD',
    'OTHER'
);

--
-- Name: payment_gateway; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.payment_gateway AS ENUM (
    'VNPAY',
    'MOMO',
    'PAYOS'
);

--
-- Name: payment_status; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.payment_status AS ENUM (
    'PENDING',
    'SUCCESS',
    'FAILED',
    'CANCELLED'
);

--
-- Name: payment_type; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.payment_type AS ENUM (
    'DEPOSIT',
    'FINAL',
    'SHIPPING',
    'REFUND'
);

--
-- Name: pen_category; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.pen_category AS ENUM (
    'BALLPOINT',
    'GEL',
    'FINELINER',
    'FOUNTAIN',
    'BRUSH',
    'MARKER'
);

--
-- Name: photo_kind; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.photo_kind AS ENUM (
    'OVERALL',
    'CLOSE_UP',
    'OTHER'
);

--
-- Name: production_status; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.production_status AS ENUM (
    'NOT_STARTED',
    'PENDING_SCHEDULE',
    'SCHEDULED',
    'PREPARING',
    'WRITING',
    'PAUSED',
    'FAILED',
    'WRITTEN',
    'PHOTO_UPLOADED',
    'REWRITE_REQUIRED',
    'FINISHED'
);

--
-- Name: qc_result; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.qc_result AS ENUM (
    'PASS',
    'FAIL'
);

--
-- Name: quotation_status; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.quotation_status AS ENUM (
    'DRAFT',
    'PENDING_APPROVAL',
    'SENT',
    'APPROVED',
    'CHANGES_REQUESTED',
    'EXPIRED',
    'CANCELLED',
    'SUPERSEDED'
);

--
-- Name: reject_reason; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.reject_reason AS ENUM (
    'TOO_OLD',
    'DAMAGED',
    'MISSING_CONTENT',
    'PROHIBITED_CONTENT',
    'OTHER'
);

--
-- Name: robot_status; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.robot_status AS ENUM (
    'AVAILABLE',
    'BUSY',
    'MAINTENANCE',
    'BROKEN'
);

--
-- Name: shipment_status; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.shipment_status AS ENUM (
    'CREATED',
    'PICKED_UP',
    'DELIVERING',
    'DELIVERED',
    'FAILED',
    'RETURNED',
    'CANCELLED'
);

--
-- Name: state_type; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.state_type AS ENUM (
    'ORDER',
    'PRODUCTION',
    'ETA'
);

--
-- Name: style_status; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.style_status AS ENUM (
    'PENDING_REVIEW',
    'APPROVED',
    'REJECTED',
    'DELETED',
    'DRAFT'
);

--
-- Name: template_kind; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.template_kind AS ENUM (
    'TYPOGRAPHY',
    'CALLIGRAPHY',
    'SINGLE_LINE_FONT'
);

--
-- Name: fn_current_actor(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.fn_current_actor() RETURNS bigint
    LANGUAGE sql STABLE
    AS $$
  SELECT NULLIF(current_setting('app.current_account_id', true), '')::bigint
$$;

--
-- Name: fn_order_state_guard(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.fn_order_state_guard() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE
  o_ok boolean := TRUE;
  p_ok boolean := TRUE;
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NEW.order_status <> 'DRAFT' OR NEW.production_status <> 'NOT_STARTED' THEN
      RAISE EXCEPTION 'Đơn mới phải ở DRAFT / NOT_STARTED' USING ERRCODE = 'P0409';
    END IF;
    RETURN NEW;
  END IF;

  -- D3: cumulative ETA postponement is derived here, never trusted from the client.
  IF NEW.eta IS DISTINCT FROM OLD.eta AND OLD.eta IS NOT NULL AND NEW.eta IS NOT NULL AND NEW.eta > OLD.eta THEN
    NEW.eta_postponed_days := OLD.eta_postponed_days + (NEW.eta - OLD.eta);
  ELSE
    NEW.eta_postponed_days := OLD.eta_postponed_days;
  END IF;

  IF NEW.order_status IS DISTINCT FROM OLD.order_status THEN
    o_ok := CASE OLD.order_status
      WHEN 'DRAFT'                  THEN NEW.order_status IN ('SUBMITTED')
      WHEN 'SUBMITTED'              THEN NEW.order_status IN ('ACCEPTED','REJECTED','NEED_INFO','CANCELLED')
      WHEN 'NEED_INFO'              THEN NEW.order_status IN ('SUBMITTED','CANCELLED')
      WHEN 'ACCEPTED'               THEN NEW.order_status IN ('AWAITING_PRIVACY','CANCELLED')
                                         OR (NEW.order_status = 'QUOTED' AND NEW.privacy_accepted_at IS NOT NULL)
      WHEN 'AWAITING_PRIVACY'       THEN NEW.order_status IN ('QUOTED','CANCELLED')
      WHEN 'QUOTED'                 THEN NEW.order_status IN ('AWAITING_DEPOSIT','ACCEPTED','CANCELLED')
      WHEN 'AWAITING_DEPOSIT'       THEN NEW.order_status IN ('CONFIRMED','CANCELLED')
      WHEN 'CONFIRMED'              THEN NEW.order_status IN ('AWAITING_ACCEPTANCE','CANCELLED')
      WHEN 'AWAITING_ACCEPTANCE'    THEN NEW.order_status IN ('AWAITING_FINAL_PAYMENT','CONFIRMED')
      WHEN 'AWAITING_FINAL_PAYMENT' THEN NEW.order_status IN ('READY_TO_DELIVER','CANCELLED')
      WHEN 'READY_TO_DELIVER'       THEN NEW.order_status IN ('DELIVERING','COMPLETED','CANCELLED')
      WHEN 'DELIVERING'             THEN NEW.order_status IN ('COMPLETED','READY_TO_DELIVER','CANCELLED')
      ELSE FALSE
    END;
    IF NOT o_ok THEN
      RAISE EXCEPTION 'Chuyển trạng thái đơn không hợp lệ: % -> %', OLD.order_status, NEW.order_status
        USING ERRCODE = 'P0409';
    END IF;
  END IF;

  IF NEW.production_status IS DISTINCT FROM OLD.production_status THEN
    p_ok := CASE OLD.production_status
      WHEN 'NOT_STARTED'      THEN NEW.production_status IN ('PENDING_SCHEDULE')
      WHEN 'PENDING_SCHEDULE' THEN NEW.production_status IN ('SCHEDULED')
      WHEN 'SCHEDULED'        THEN NEW.production_status IN ('PREPARING','PENDING_SCHEDULE')
      WHEN 'PREPARING'        THEN NEW.production_status IN ('WRITING','FAILED')
      WHEN 'WRITING'          THEN NEW.production_status IN ('PAUSED','WRITTEN','FAILED')
      WHEN 'PAUSED'           THEN NEW.production_status IN ('WRITING','FAILED')
      WHEN 'FAILED'           THEN NEW.production_status IN ('PENDING_SCHEDULE')
      WHEN 'WRITTEN'          THEN NEW.production_status IN ('PHOTO_UPLOADED','REWRITE_REQUIRED')
      WHEN 'PHOTO_UPLOADED'   THEN NEW.production_status IN ('FINISHED','REWRITE_REQUIRED')
      WHEN 'REWRITE_REQUIRED' THEN NEW.production_status IN ('PENDING_SCHEDULE')
      ELSE FALSE
    END;
    -- D1: a cancelled order may reset production from ANY state (BR-14 pre-start, BR-16 after start).
    IF NOT p_ok AND NEW.order_status = 'CANCELLED' AND NEW.production_status = 'NOT_STARTED' THEN
      p_ok := TRUE;
    END IF;
    IF NOT p_ok THEN
      RAISE EXCEPTION 'Chuyển trạng thái sản xuất không hợp lệ: % -> %', OLD.production_status, NEW.production_status
        USING ERRCODE = 'P0409';
    END IF;
  END IF;

  -- BR-17 / bảng 2.5.3. D1: a CANCELLED order is exempt from the "production only when CONFIRMED" rule.
  IF NEW.order_status <> 'CANCELLED' AND NEW.production_status <> 'NOT_STARTED' AND NEW.order_status NOT IN
       ('CONFIRMED','AWAITING_ACCEPTANCE','AWAITING_FINAL_PAYMENT','READY_TO_DELIVER','DELIVERING','COMPLETED') THEN
    RAISE EXCEPTION 'Sản xuất chỉ bắt đầu khi đơn CONFIRMED (BR-17)' USING ERRCODE = 'P0409';
  END IF;
  IF NEW.order_status = 'CONFIRMED' AND OLD.order_status = 'AWAITING_DEPOSIT' AND NEW.production_status <> 'PENDING_SCHEDULE' THEN
    RAISE EXCEPTION 'Cọc thành công phải chuyển sản xuất sang PENDING_SCHEDULE' USING ERRCODE = 'P0409';
  END IF;
  IF NEW.order_status = 'AWAITING_ACCEPTANCE' AND NEW.production_status <> 'PHOTO_UPLOADED' THEN
    RAISE EXCEPTION 'Đơn chỉ chờ nghiệm thu khi sản xuất PHOTO_UPLOADED (BR-17)' USING ERRCODE = 'P0409';
  END IF;
  IF NEW.order_status IN ('AWAITING_FINAL_PAYMENT','READY_TO_DELIVER','DELIVERING','COMPLETED')
     AND NEW.production_status <> 'FINISHED' THEN
    RAISE EXCEPTION 'Đơn chỉ được thanh toán cuối/giao khi sản xuất FINISHED (BR-17)' USING ERRCODE = 'P0409';
  END IF;
  IF OLD.order_status = 'AWAITING_ACCEPTANCE' AND NEW.order_status = 'CONFIRMED'
     AND NEW.production_status NOT IN ('REWRITE_REQUIRED','PENDING_SCHEDULE') THEN
    RAISE EXCEPTION 'Yêu cầu viết lại phải chuyển sản xuất sang REWRITE_REQUIRED' USING ERRCODE = 'P0409';
  END IF;
  -- BR-14 / BR-16
  IF NEW.order_status = 'CANCELLED' AND OLD.order_status = 'CONFIRMED'
     AND OLD.production_status IN ('WRITING','PAUSED','WRITTEN','PHOTO_UPLOADED','REWRITE_REQUIRED','FAILED')
     AND NEW.eta_postponed_days <= COALESCE((SELECT (value #>> '{}')::int FROM system_settings WHERE key = 'eta_cancel_threshold_days'), 7) THEN
    RAISE EXCEPTION 'Không thể huỷ đơn đã bắt đầu viết (BR-14)' USING ERRCODE = 'P0409';
  END IF;

  IF NEW.order_status IS DISTINCT FROM OLD.order_status THEN
    CASE NEW.order_status
      WHEN 'SUBMITTED' THEN NEW.submitted_at := COALESCE(NEW.submitted_at, now());
      WHEN 'CONFIRMED' THEN NEW.confirmed_at := COALESCE(NEW.confirmed_at, now());
      WHEN 'AWAITING_ACCEPTANCE' THEN NEW.awaiting_acceptance_at := now(); NEW.acceptance_reminded_at := NULL;
      WHEN 'COMPLETED' THEN NEW.completed_at := now();
      WHEN 'CANCELLED' THEN NEW.cancelled_at := now();
      ELSE NULL;
    END CASE;
  END IF;
  IF OLD.order_status = 'DRAFT' AND NEW.order_status = 'DRAFT' THEN
    NEW.last_saved_at := now();
  END IF;
  RETURN NEW;
END $$;

--
-- Name: fn_order_status_history(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.fn_order_status_history() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE
  v_actor  bigint := fn_current_actor();
  v_reason text   := NULLIF(current_setting('app.status_reason', true), '');
BEGIN
  IF TG_OP = 'INSERT' THEN
    INSERT INTO status_histories (order_id, state_type, from_status, to_status, actor_id)
    VALUES (NEW.id, 'ORDER', NULL, NEW.order_status::text, COALESCE(v_actor, NEW.customer_id));
    RETURN NEW;
  END IF;
  IF NEW.order_status IS DISTINCT FROM OLD.order_status THEN
    INSERT INTO status_histories (order_id, state_type, from_status, to_status, reason, actor_id)
    VALUES (NEW.id, 'ORDER', OLD.order_status::text, NEW.order_status::text, v_reason, v_actor);
  END IF;
  IF NEW.production_status IS DISTINCT FROM OLD.production_status THEN
    INSERT INTO status_histories (order_id, state_type, from_status, to_status, reason, actor_id)
    VALUES (NEW.id, 'PRODUCTION', OLD.production_status::text, NEW.production_status::text, v_reason, v_actor);
  END IF;
  IF NEW.eta IS DISTINCT FROM OLD.eta AND OLD.eta IS NOT NULL THEN
    IF v_reason IS NULL THEN
      RAISE EXCEPTION 'Dời ETA phải có lý do (BR-16): SET LOCAL app.status_reason' USING ERRCODE = 'P0409';
    END IF;
    INSERT INTO status_histories (order_id, state_type, old_eta, new_eta, reason, actor_id)
    VALUES (NEW.id, 'ETA', OLD.eta, NEW.eta, v_reason, v_actor);
  END IF;
  RETURN NEW;
END $$;

--
-- Name: fn_photo_uploaded_guard(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.fn_photo_uploaded_guard() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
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
END $$;

--
-- Name: fn_production_snapshot_immutable(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.fn_production_snapshot_immutable() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
    BEGIN
        IF NEW.package_id IS DISTINCT FROM OLD.package_id OR NEW.order_id IS DISTINCT FROM OLD.order_id
           OR NEW.sketch_id IS DISTINCT FROM OLD.sketch_id OR NEW.quotation_id IS DISTINCT FROM OLD.quotation_id
           OR NEW.payment_id IS DISTINCT FROM OLD.payment_id OR NEW.schema_version IS DISTINCT FROM OLD.schema_version
           OR NEW.payload IS DISTINCT FROM OLD.payload OR NEW.payload_sha256 IS DISTINCT FROM OLD.payload_sha256
           OR NEW.signature IS DISTINCT FROM OLD.signature OR NEW.key_id IS DISTINCT FROM OLD.key_id
           OR NEW.created_by IS DISTINCT FROM OLD.created_by OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
            RAISE EXCEPTION 'production snapshot % is immutable', OLD.id USING ERRCODE = 'check_violation';
        END IF;
        IF OLD.revoked_at IS NOT NULL AND (NEW.revoked_at IS DISTINCT FROM OLD.revoked_at
                                           OR NEW.revoked_reason IS DISTINCT FROM OLD.revoked_reason) THEN
            RAISE EXCEPTION 'production snapshot % is already revoked', OLD.id USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END $$;

--
-- Name: fn_review_guard(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.fn_review_guard() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM orders o
                 WHERE o.id = NEW.order_id AND o.customer_id = NEW.customer_id
                   AND o.order_status = 'COMPLETED') THEN
    RAISE EXCEPTION 'Chỉ đánh giá được đơn đã hoàn thành của chính mình' USING ERRCODE = 'P0409';
  END IF;
  RETURN NEW;
END $$;

--
-- Name: fn_set_updated_at(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.fn_set_updated_at() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
  NEW.updated_at := now();
  RETURN NEW;
END $$;

--
-- Name: fn_sketch_approval_immutable(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.fn_sketch_approval_immutable() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
    BEGIN
        RAISE EXCEPTION 'sketch_approvals % is append-only', OLD.id USING ERRCODE = 'check_violation';
    END $$;

--
-- Name: paper_positions_fill_sheet(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.paper_positions_fill_sheet() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
       BEGIN
           IF NEW.sheet IS NULL THEN NEW.sheet := NEW.paper_size::text; END IF;
           RETURN NEW;
       END $$;

SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: accounts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.accounts (
    id bigint NOT NULL,
    role_id smallint NOT NULL,
    email character varying(255) NOT NULL,
    password_hash character varying(255) NOT NULL,
    full_name character varying(150) NOT NULL,
    phone character varying(20),
    phone_verified_at timestamp with time zone,
    status public.account_status DEFAULT 'ACTIVE'::public.account_status NOT NULL,
    failed_login_count smallint DEFAULT 0 NOT NULL,
    locked_until timestamp with time zone,
    addresses jsonb DEFAULT '[]'::jsonb NOT NULL,
    created_by bigint,
    last_login_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    must_change_password boolean DEFAULT false NOT NULL,
    CONSTRAINT accounts_addresses_check CHECK ((jsonb_typeof(addresses) = 'array'::text)),
    CONSTRAINT chk_accounts_failed_login CHECK ((failed_login_count >= 0))
);

--
-- Name: COLUMN accounts.must_change_password; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.accounts.must_change_password IS 'The password was chosen by someone else (Admin): only a password change, the own profile and signing out until it is changed';

--
-- Name: accounts_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.accounts ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.accounts_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

--
-- Name: ai_chat_consents; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ai_chat_consents (
    id bigint NOT NULL,
    account_id bigint NOT NULL,
    policy_version character varying(20) NOT NULL,
    accepted_at timestamp with time zone DEFAULT now() NOT NULL,
    withdrawn_at timestamp with time zone
);

--
-- Name: TABLE ai_chat_consents; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.ai_chat_consents IS 'Customer consent to the AI chat data policy, one row per account and policy version';

--
-- Name: ai_chat_consents_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.ai_chat_consents_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: ai_chat_consents_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.ai_chat_consents_id_seq OWNED BY public.ai_chat_consents.id;

--
-- Name: ai_messages; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ai_messages (
    id bigint NOT NULL,
    session_id bigint NOT NULL,
    role character varying(10) NOT NULL,
    content text NOT NULL,
    status character varying(10) DEFAULT 'OK'::character varying NOT NULL,
    provider character varying(20),
    model character varying(80),
    model_calls smallint DEFAULT 0 NOT NULL,
    input_tokens integer,
    output_tokens integer,
    cost_usd numeric(12,6),
    latency_ms integer,
    input_sha256 character(64),
    attempts jsonb,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    client_ref character varying(64),
    CONSTRAINT ai_messages_role_check CHECK (((role)::text = ANY (ARRAY[('USER'::character varying)::text, ('ASSISTANT'::character varying)::text]))),
    CONSTRAINT ai_messages_status_check CHECK (((status)::text = ANY (ARRAY[('OK'::character varying)::text, ('FAILED'::character varying)::text, ('CAPPED'::character varying)::text])))
);

--
-- Name: ai_messages_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.ai_messages_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: ai_messages_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.ai_messages_id_seq OWNED BY public.ai_messages.id;

--
-- Name: ai_proposals; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ai_proposals (
    id bigint NOT NULL,
    order_id bigint NOT NULL,
    session_id bigint NOT NULL,
    message_id bigint NOT NULL,
    parent_proposal_id bigint,
    status character varying(10) DEFAULT 'PENDING'::character varying NOT NULL,
    base_state_hash character(64) NOT NULL,
    before_state jsonb NOT NULL,
    after_state jsonb NOT NULL,
    changes jsonb DEFAULT '[]'::jsonb NOT NULL,
    estimate jsonb,
    sketch_revision_id bigint,
    sketch_revision_ids bigint[] DEFAULT '{}'::bigint[] NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    decided_at timestamp with time zone,
    CONSTRAINT chk_ai_proposals_decided CHECK ((((status)::text = 'PENDING'::text) = (decided_at IS NULL))),
    CONSTRAINT chk_ai_proposals_status CHECK (((status)::text = ANY (ARRAY[('PENDING'::character varying)::text, ('APPLIED'::character varying)::text, ('REJECTED'::character varying)::text])))
);

--
-- Name: TABLE ai_proposals; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.ai_proposals IS 'Changes the order assistant proposes; the order changes only when the customer applies one';

--
-- Name: ai_proposals_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.ai_proposals_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: ai_proposals_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.ai_proposals_id_seq OWNED BY public.ai_proposals.id;

--
-- Name: ai_sessions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ai_sessions (
    id bigint NOT NULL,
    draft_id bigint,
    customer_id bigint NOT NULL,
    provider character varying(20),
    model character varying(80),
    consented_at timestamp with time zone NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    last_message_at timestamp with time zone,
    order_id bigint,
    flags jsonb DEFAULT '[]'::jsonb NOT NULL,
    title character varying(120),
    deleted_at timestamp with time zone,
    deleted_reason character varying(12),
    CONSTRAINT chk_ai_sessions_deleted CHECK ((((deleted_at IS NULL) = (deleted_reason IS NULL)) AND ((deleted_reason IS NULL) OR ((deleted_reason)::text = ANY (ARRAY[('CUSTOMER'::character varying)::text, ('RETENTION'::character varying)::text]))))),
    CONSTRAINT chk_ai_sessions_target CHECK ((num_nonnulls(draft_id, order_id) = 1))
);

--
-- Name: COLUMN ai_sessions.deleted_reason; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.ai_sessions.deleted_reason IS 'CUSTOMER (deleted while the order was a draft) | RETENTION (purge job)';

--
-- Name: ai_sessions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.ai_sessions_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: ai_sessions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.ai_sessions_id_seq OWNED BY public.ai_sessions.id;

--
-- Name: ai_tool_calls; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ai_tool_calls (
    id bigint NOT NULL,
    message_id bigint NOT NULL,
    name character varying(40) NOT NULL,
    args jsonb DEFAULT '{}'::jsonb NOT NULL,
    result jsonb,
    ok boolean NOT NULL,
    revision_id bigint,
    duration_ms integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    sketch_revision_id bigint
);

--
-- Name: ai_tool_calls_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.ai_tool_calls_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: ai_tool_calls_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.ai_tool_calls_id_seq OWNED BY public.ai_tool_calls.id;

--
-- Name: alembic_version; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.alembic_version (
    version_num character varying(32) NOT NULL
);

--
-- Name: alert_catalog; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.alert_catalog (
    code character varying(40) NOT NULL,
    level smallint NOT NULL,
    title_vi text NOT NULL,
    action_vi text NOT NULL,
    estop_advised boolean DEFAULT false NOT NULL,
    notify_roles text[] DEFAULT '{}'::text[] NOT NULL,
    send_email boolean DEFAULT false NOT NULL,
    threshold jsonb,
    is_active boolean DEFAULT true NOT NULL,
    updated_by bigint,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT alert_catalog_level_check CHECK (((level >= 1) AND (level <= 4))),
    CONSTRAINT chk_alert_level4_is_estop CHECK (((level = 4) = estop_advised))
);

--
-- Name: audit_logs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.audit_logs (
    id bigint NOT NULL,
    actor_id bigint,
    action character varying(60) NOT NULL,
    entity_type character varying(40),
    entity_id bigint,
    old_value jsonb,
    new_value jsonb,
    reason text,
    policy_version character varying(20),
    ip_address inet,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT chk_audit_privacy CHECK ((((action)::text <> ALL (ARRAY[('PRIVACY_ACCEPT'::character varying)::text, ('PRIVACY_DECLINE'::character varying)::text])) OR (policy_version IS NOT NULL)))
);

--
-- Name: audit_logs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.audit_logs ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.audit_logs_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

--
-- Name: auth_sessions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.auth_sessions (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    account_id bigint NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    revoked_at timestamp with time zone,
    ip_address inet,
    user_agent character varying(255),
    CONSTRAINT chk_auth_sessions_expiry CHECK ((expires_at > created_at))
);

--
-- Name: calibrations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.calibrations (
    id bigint NOT NULL,
    job_id bigint NOT NULL,
    robot_id bigint NOT NULL,
    technician_id bigint NOT NULL,
    paper_type_id bigint,
    pen_type_id bigint,
    checklist jsonb,
    force_zero_offset numeric(8,4),
    probe_points jsonb NOT NULL,
    frame_transform jsonb,
    height_map jsonb,
    force_curve jsonb,
    is_valid boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

--
-- Name: calibrations_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.calibrations ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.calibrations_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

--
-- Name: gripper_calibrations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.gripper_calibrations (
    id bigint NOT NULL,
    robot_id bigint NOT NULL,
    device_id character varying(40) NOT NULL,
    version character varying(20) NOT NULL,
    firmware character varying(30),
    sensor_model character varying(80),
    gripper_id character varying(80),
    method character varying(30) NOT NULL,
    profile jsonb NOT NULL,
    quality jsonb NOT NULL,
    max_force_n numeric(6,3) NOT NULL,
    reference text NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    retired_at timestamp with time zone,
    retired_reason text,
    calibrated_by bigint NOT NULL,
    calibrated_at timestamp with time zone NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT gripper_calibrations_max_force_n_check CHECK ((max_force_n > (0)::numeric))
);

--
-- Name: TABLE gripper_calibrations; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.gripper_calibrations IS 'Hall sensor -> force calibration of a robot''s gripper, measured at the workstation against a reference force; at most one active row per robot';

--
-- Name: gripper_calibrations_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.gripper_calibrations_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: gripper_calibrations_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.gripper_calibrations_id_seq OWNED BY public.gripper_calibrations.id;

--
-- Name: handwriting_style_pages; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.handwriting_style_pages (
    id bigint NOT NULL,
    style_id bigint NOT NULL,
    page_no smallint NOT NULL,
    file_url text NOT NULL,
    mime_type character varying(50) NOT NULL,
    read_result jsonb NOT NULL,
    uploaded_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT handwriting_style_pages_page_no_check CHECK (((page_no >= 1) AND (page_no <= 20)))
);

--
-- Name: TABLE handwriting_style_pages; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.handwriting_style_pages IS 'OT-2 Phase O2: photographed pages of a handwriting sample sheet and what was read from each box';

--
-- Name: handwriting_style_pages_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.handwriting_style_pages_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: handwriting_style_pages_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.handwriting_style_pages_id_seq OWNED BY public.handwriting_style_pages.id;

--
-- Name: handwriting_styles; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.handwriting_styles (
    id bigint NOT NULL,
    owner_id bigint NOT NULL,
    source_order_id bigint,
    name character varying(150) NOT NULL,
    glyph_set_uri text,
    coverage_pct numeric(5,2),
    status public.style_status DEFAULT 'PENDING_REVIEW'::public.style_status NOT NULL,
    right_to_use_confirmed boolean DEFAULT false NOT NULL,
    keep_consent boolean DEFAULT false NOT NULL,
    approved_by bigint,
    approved_at timestamp with time zone,
    delete_after timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    sheet_version character varying(20),
    review_note text,
    rejected_samples jsonb DEFAULT '[]'::jsonb NOT NULL,
    submitted_at timestamp with time zone,
    CONSTRAINT handwriting_styles_coverage_pct_check CHECK (((coverage_pct >= (0)::numeric) AND (coverage_pct <= (100)::numeric)))
);

--
-- Name: handwriting_styles_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.handwriting_styles ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.handwriting_styles_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

--
-- Name: htr_readings; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.htr_readings (
    id bigint NOT NULL,
    order_id bigint NOT NULL,
    input_id bigint,
    source_key character(64) NOT NULL,
    status character varying(10) NOT NULL,
    provider character varying(20),
    model character varying(80),
    transcript text,
    input_tokens integer,
    output_tokens integer,
    attempts jsonb DEFAULT '[]'::jsonb NOT NULL,
    consent_by bigint,
    consent_text text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT chk_htr_read_has_text CHECK ((((status)::text <> 'READ'::text) OR ((transcript IS NOT NULL) AND (provider IS NOT NULL)))),
    CONSTRAINT htr_readings_status_check CHECK (((status)::text = ANY (ARRAY[('READ'::character varying)::text, ('FAILED'::character varying)::text])))
);

--
-- Name: TABLE htr_readings; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.htr_readings IS 'V2 Phase E2b: AI transcript of a customer photo (OT-1) read with the customer''s consent; region text hints are computed from it';

--
-- Name: htr_readings_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.htr_readings_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: htr_readings_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.htr_readings_id_seq OWNED BY public.htr_readings.id;

--
-- Name: incidents; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.incidents (
    id bigint NOT NULL,
    job_id bigint,
    robot_id bigint,
    reported_by bigint NOT NULL,
    type public.incident_type NOT NULL,
    description text NOT NULL,
    photo_urls text[] DEFAULT '{}'::text[] NOT NULL,
    robot_status_after public.robot_status,
    resolved_by bigint,
    resolved_at timestamp with time zone,
    resolution_note text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT chk_incident_target CHECK (((job_id IS NOT NULL) OR (robot_id IS NOT NULL)))
);

--
-- Name: incidents_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.incidents ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.incidents_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

--
-- Name: ink_colors; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ink_colors (
    id bigint NOT NULL,
    pen_type_id bigint NOT NULL,
    name character varying(60) NOT NULL,
    hex_code character(7),
    unit_price numeric(14,0) DEFAULT 0 NOT NULL,
    stock_qty integer DEFAULT 0 NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    specs jsonb DEFAULT '{}'::jsonb NOT NULL,
    image_path text,
    image_updated_at timestamp with time zone,
    min_qty integer DEFAULT 1 NOT NULL,
    CONSTRAINT chk_ink_min_qty CHECK ((min_qty >= 0)),
    CONSTRAINT ink_colors_hex_code_check CHECK ((hex_code ~ '^#[0-9A-Fa-f]{6}$'::text)),
    CONSTRAINT ink_colors_stock_qty_check CHECK ((stock_qty >= 0)),
    CONSTRAINT ink_colors_unit_price_check CHECK ((unit_price >= (0)::numeric))
);

--
-- Name: COLUMN ink_colors.image_path; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.ink_colors.image_path IS 'Object path of the product photo in the public catalog media bucket (NULL: none)';

--
-- Name: COLUMN ink_colors.min_qty; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.ink_colors.min_qty IS 'Manager minimum level (unit: pens of this colour)';

--
-- Name: ink_colors_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.ink_colors ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.ink_colors_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

--
-- Name: job_events; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.job_events (
    id bigint NOT NULL,
    job_id bigint NOT NULL,
    event_type public.job_event_type NOT NULL,
    actor_id bigint,
    incident_id bigint,
    stroke_index integer,
    force_summary jsonb,
    payload jsonb,
    occurred_at timestamp with time zone DEFAULT now() NOT NULL
);

--
-- Name: job_events_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.job_events ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.job_events_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

--
-- Name: material_profiles; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.material_profiles (
    id bigint NOT NULL,
    paper_type_id bigint NOT NULL,
    pen_type_id bigint NOT NULL,
    ink_color_id bigint NOT NULL,
    robot_id bigint,
    line_width_mm numeric(4,2),
    darkness numeric(4,3),
    bleed_mm numeric(4,2),
    v_max_mm_s numeric(5,1),
    status character varying(12) DEFAULT 'UNCALIBRATED'::character varying NOT NULL,
    method text,
    evidence_uri text,
    note text,
    measured_by bigint,
    measured_at timestamp with time zone,
    verified_by bigint,
    verified_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT chk_profile_measured CHECK ((((status)::text = 'UNCALIBRATED'::text) OR ((line_width_mm IS NOT NULL) AND (measured_at IS NOT NULL)))),
    CONSTRAINT chk_profile_verified CHECK ((((status)::text <> 'VERIFIED'::text) OR (verified_at IS NOT NULL))),
    CONSTRAINT material_profiles_bleed_mm_check CHECK ((bleed_mm >= (0)::numeric)),
    CONSTRAINT material_profiles_darkness_check CHECK (((darkness >= (0)::numeric) AND (darkness <= (1)::numeric))),
    CONSTRAINT material_profiles_line_width_mm_check CHECK ((line_width_mm > (0)::numeric)),
    CONSTRAINT material_profiles_status_check CHECK (((status)::text = ANY (ARRAY[('UNCALIBRATED'::character varying)::text, ('MEASURED'::character varying)::text, ('VERIFIED'::character varying)::text]))),
    CONSTRAINT material_profiles_v_max_mm_s_check CHECK ((v_max_mm_s > (0)::numeric))
);

--
-- Name: material_profiles_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.material_profiles_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: material_profiles_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.material_profiles_id_seq OWNED BY public.material_profiles.id;

--
-- Name: messages; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.messages (
    id bigint NOT NULL,
    order_id bigint NOT NULL,
    sender_id bigint NOT NULL,
    body text,
    attachments jsonb DEFAULT '[]'::jsonb NOT NULL,
    read_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    kind character varying(20) DEFAULT 'TEXT'::character varying NOT NULL,
    CONSTRAINT chk_message_not_empty CHECK ((((kind)::text = 'ORDER_CARD'::text) OR (body IS NOT NULL) OR (jsonb_array_length(attachments) > 0))),
    CONSTRAINT chk_messages_kind CHECK (((kind)::text = ANY (ARRAY[('TEXT'::character varying)::text, ('ORDER_CARD'::character varying)::text])))
);

--
-- Name: messages_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.messages ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.messages_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

--
-- Name: notifications; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.notifications (
    id bigint NOT NULL,
    account_id bigint NOT NULL,
    order_id bigint,
    type public.notification_type NOT NULL,
    msg_code character varying(10),
    title character varying(200) NOT NULL,
    body text NOT NULL,
    channel public.notification_channel NOT NULL,
    is_read boolean DEFAULT false NOT NULL,
    read_at timestamp with time zone,
    sent_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT chk_notification_read CHECK ((is_read = (read_at IS NOT NULL)))
);

--
-- Name: notifications_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.notifications ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.notifications_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

--
-- Name: order_inputs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.order_inputs (
    id bigint NOT NULL,
    order_id bigint NOT NULL,
    kind public.order_input_kind NOT NULL,
    sort_order smallint DEFAULT 0 NOT NULL,
    file_url text,
    mime_type character varying(50),
    file_size_bytes bigint,
    rotation_deg smallint DEFAULT 0,
    crop_box jsonb,
    quality_result jsonb,
    is_quality_warning boolean DEFAULT false NOT NULL,
    text_content text,
    template_id bigint,
    handwriting_style_id bigint,
    font_size_mm numeric(5,2),
    alignment character varying(10),
    layout jsonb,
    canvas_data jsonb,
    deleted_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT chk_input_payload CHECK ((((kind = ANY (ARRAY['ORIGINAL_IMAGE'::public.order_input_kind, 'HANDWRITING_SAMPLE'::public.order_input_kind])) AND ((file_url IS NOT NULL) OR (deleted_at IS NOT NULL))) OR (kind = 'TEXT_CONTENT'::public.order_input_kind) OR ((kind = 'CANVAS'::public.order_input_kind) AND ((canvas_data IS NOT NULL) OR (deleted_at IS NOT NULL))))),
    CONSTRAINT order_inputs_alignment_check CHECK (((alignment)::text = ANY (ARRAY[('LEFT'::character varying)::text, ('CENTER'::character varying)::text, ('RIGHT'::character varying)::text, ('JUSTIFY'::character varying)::text]))),
    CONSTRAINT order_inputs_file_size_bytes_check CHECK (((file_size_bytes > 0) AND (file_size_bytes <= 20971520))),
    CONSTRAINT order_inputs_font_size_mm_check CHECK ((font_size_mm > (0)::numeric)),
    CONSTRAINT order_inputs_mime_type_check CHECK (((mime_type)::text = ANY (ARRAY[('image/jpeg'::character varying)::text, ('image/png'::character varying)::text, ('application/pdf'::character varying)::text]))),
    CONSTRAINT order_inputs_rotation_deg_check CHECK ((rotation_deg = ANY (ARRAY[0, 90, 180, 270])))
);

--
-- Name: order_inputs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.order_inputs ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.order_inputs_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

--
-- Name: orders; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.orders (
    id bigint NOT NULL,
    code character varying(20) NOT NULL,
    customer_id bigint NOT NULL,
    order_type public.order_type NOT NULL,
    order_status public.order_status DEFAULT 'DRAFT'::public.order_status NOT NULL,
    production_status public.production_status DEFAULT 'NOT_STARTED'::public.production_status NOT NULL,
    paper_type_id bigint,
    pen_type_id bigint,
    ink_color_id bigint,
    workshop_suggest_materials boolean DEFAULT false NOT NULL,
    quantity integer DEFAULT 1 NOT NULL,
    char_count integer,
    complexity public.complexity_level,
    estimated_price_min numeric(14,0),
    estimated_price_max numeric(14,0),
    total_amount numeric(14,0),
    deposit_pct numeric(5,2),
    deposit_amount numeric(14,0),
    customer_note text,
    terms_accepted_at timestamp with time zone,
    assigned_staff_id bigint,
    assigned_by bigint,
    reject_reason public.reject_reason,
    reject_note text,
    info_request_note text,
    privacy_policy_version character varying(20),
    privacy_accepted_at timestamp with time zone,
    privacy_declined_at timestamp with time zone,
    keep_stroke_set boolean DEFAULT false NOT NULL,
    eta date,
    eta_postponed_days integer DEFAULT 0 NOT NULL,
    free_rewrite_used boolean DEFAULT false NOT NULL,
    delivery_method public.delivery_method,
    delivery_address jsonb,
    pickup_slot_start timestamp with time zone,
    pickup_slot_end timestamp with time zone,
    last_saved_at timestamp with time zone DEFAULT now() NOT NULL,
    submitted_at timestamp with time zone,
    confirmed_at timestamp with time zone,
    accepted_product_at timestamp with time zone,
    received_confirmed_at timestamp with time zone,
    completed_at timestamp with time zone,
    cancelled_at timestamp with time zone,
    cancel_reason text,
    inputs_purged_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    awaiting_acceptance_at timestamp with time zone,
    acceptance_reminded_at timestamp with time zone,
    shipping_carrier public.carrier,
    shipping_service_code character varying(30),
    shipping_eta timestamp with time zone,
    restoration_mode character varying(10),
    physical_watermark boolean DEFAULT false NOT NULL,
    current_sketch_revision_id bigint,
    showcase_consent boolean,
    showcase_consent_at timestamp with time zone,
    CONSTRAINT chk_orders_estimate CHECK (((estimated_price_min IS NULL) OR (estimated_price_max IS NULL) OR (estimated_price_min <= estimated_price_max))),
    CONSTRAINT chk_orders_materials_after_submit CHECK (((order_status = ANY (ARRAY['DRAFT'::public.order_status, 'CANCELLED'::public.order_status])) OR workshop_suggest_materials OR ((paper_type_id IS NOT NULL) AND (pen_type_id IS NOT NULL) AND (ink_color_id IS NOT NULL)))),
    CONSTRAINT chk_orders_pickup_slot CHECK (((pickup_slot_end IS NULL) OR (pickup_slot_end > pickup_slot_start))),
    CONSTRAINT chk_orders_privacy_before_quote CHECK (((order_status <> ALL (ARRAY['QUOTED'::public.order_status, 'AWAITING_DEPOSIT'::public.order_status, 'CONFIRMED'::public.order_status, 'AWAITING_ACCEPTANCE'::public.order_status, 'AWAITING_FINAL_PAYMENT'::public.order_status, 'READY_TO_DELIVER'::public.order_status, 'DELIVERING'::public.order_status, 'COMPLETED'::public.order_status])) OR (privacy_accepted_at IS NOT NULL))),
    CONSTRAINT chk_orders_reject CHECK (((order_status <> 'REJECTED'::public.order_status) OR (reject_reason IS NOT NULL))),
    CONSTRAINT chk_orders_restoration_mode CHECK (((restoration_mode)::text = ANY (ARRAY[('FAITHFUL'::character varying)::text, ('ASSISTED'::character varying)::text]))),
    CONSTRAINT chk_orders_shipping_service CHECK (((shipping_carrier IS NULL) = (shipping_service_code IS NULL))),
    CONSTRAINT chk_orders_staff_after_accept CHECK (((order_status = ANY (ARRAY['DRAFT'::public.order_status, 'SUBMITTED'::public.order_status, 'NEED_INFO'::public.order_status, 'REJECTED'::public.order_status, 'CANCELLED'::public.order_status])) OR (assigned_staff_id IS NOT NULL))),
    CONSTRAINT orders_char_count_check CHECK ((char_count >= 0)),
    CONSTRAINT orders_deposit_amount_check CHECK ((deposit_amount >= (0)::numeric)),
    CONSTRAINT orders_deposit_pct_check CHECK (((deposit_pct > (0)::numeric) AND (deposit_pct <= (100)::numeric))),
    CONSTRAINT orders_estimated_price_max_check CHECK ((estimated_price_max >= (0)::numeric)),
    CONSTRAINT orders_estimated_price_min_check CHECK ((estimated_price_min >= (0)::numeric)),
    CONSTRAINT orders_eta_postponed_days_check CHECK ((eta_postponed_days >= 0)),
    CONSTRAINT orders_quantity_check CHECK ((quantity >= 1)),
    CONSTRAINT orders_total_amount_check CHECK ((total_amount >= (0)::numeric))
);

--
-- Name: COLUMN orders.showcase_consent; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.orders.showcase_consent IS 'Customer allows photos of the written product on the home page: null = not asked, true = yes, false = no';

--
-- Name: orders_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.orders ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.orders_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

--
-- Name: paper_pen_compats; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.paper_pen_compats (
    paper_type_id bigint NOT NULL,
    pen_type_id bigint NOT NULL,
    is_compatible boolean NOT NULL,
    note character varying(255),
    updated_by bigint,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);

--
-- Name: paper_positions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.paper_positions (
    id bigint NOT NULL,
    robot_id bigint NOT NULL,
    paper_type_id bigint,
    probe_points jsonb NOT NULL,
    frame_transform jsonb,
    note text,
    is_active boolean DEFAULT true NOT NULL,
    measured_by bigint,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    retired_by bigint,
    retired_at timestamp with time zone,
    paper_size public.paper_size NOT NULL,
    measured_points jsonb,
    sheet character varying(16) NOT NULL,
    CONSTRAINT chk_paper_position_points CHECK (((jsonb_typeof(probe_points) = 'array'::text) AND (jsonb_array_length(probe_points) >= 4))),
    CONSTRAINT chk_paper_position_retired CHECK ((is_active = (retired_at IS NULL))),
    CONSTRAINT ck_paper_positions_sheet CHECK (((sheet)::text ~ '^(A4|A5|A6|[0-9]{2,3}(\.5)?x[0-9]{2,3}(\.5)?)$'::text))
);

--
-- Name: TABLE paper_positions; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.paper_positions IS 'Measured position of one paper size on one robot table; a job on a paper of that size takes it as its calibration';

--
-- Name: COLUMN paper_positions.paper_type_id; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.paper_positions.paper_type_id IS 'Paper type the technician picked when measuring, if any (informational since 0037)';

--
-- Name: COLUMN paper_positions.probe_points; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.paper_positions.probe_points IS '[{x,y,z}] in the robot base frame, mm: P0 top-left, P1 top-right, P2 bottom-left, then check points';

--
-- Name: COLUMN paper_positions.frame_transform; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.paper_positions.frame_transform IS 'Motion and workspace block sent with the calibration (schema vhrs-motion/1); NULL = none saved';

--
-- Name: COLUMN paper_positions.is_active; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.paper_positions.is_active IS 'The row in use for this robot and size; measuring again or retiring sets it to false';

--
-- Name: COLUMN paper_positions.paper_size; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.paper_positions.paper_size IS 'Standard size that holds the sheet (A4/A5/A6)';

--
-- Name: COLUMN paper_positions.measured_points; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.paper_positions.measured_points IS 'Corners as measured; probe_points holds the sheet-sized rectangle fitted to them (NULL = saved before 0038, uncorrected)';

--
-- Name: COLUMN paper_positions.sheet; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.paper_positions.sheet IS 'Sheet the corners were measured for: A4/A5/A6 or WxH in mm; one row in use per robot and sheet';

--
-- Name: paper_positions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.paper_positions_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: paper_positions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.paper_positions_id_seq OWNED BY public.paper_positions.id;

--
-- Name: paper_types; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.paper_types (
    id bigint NOT NULL,
    code character varying(30) NOT NULL,
    name character varying(120) NOT NULL,
    gsm smallint NOT NULL,
    surface public.paper_surface NOT NULL,
    size public.paper_size NOT NULL,
    unit_price numeric(14,0) NOT NULL,
    stock_qty integer DEFAULT 0 NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    specs jsonb DEFAULT '{}'::jsonb NOT NULL,
    image_path text,
    image_updated_at timestamp with time zone,
    min_qty integer DEFAULT 10 NOT NULL,
    face_path text,
    face_updated_at timestamp with time zone,
    sheet_width_mm numeric(5,1),
    sheet_height_mm numeric(5,1),
    orientation public.paper_orientation DEFAULT 'PORTRAIT'::public.paper_orientation NOT NULL,
    CONSTRAINT chk_paper_min_qty CHECK ((min_qty >= 0)),
    CONSTRAINT ck_paper_types_sheet CHECK ((((sheet_width_mm IS NULL) AND (sheet_height_mm IS NULL)) OR ((sheet_width_mm >= (30)::numeric) AND (sheet_width_mm <= (297)::numeric) AND ((sheet_height_mm >= (30)::numeric) AND (sheet_height_mm <= (297)::numeric))))),
    CONSTRAINT paper_types_gsm_check CHECK ((gsm > 0)),
    CONSTRAINT paper_types_stock_qty_check CHECK ((stock_qty >= 0)),
    CONSTRAINT paper_types_unit_price_check CHECK ((unit_price >= (0)::numeric))
);

--
-- Name: COLUMN paper_types.size; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.paper_types.size IS 'Size class the Manager files the paper under (A4, A5, A6, A7, A8, B5, B6, DL, SQ150)';

--
-- Name: COLUMN paper_types.image_path; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.paper_types.image_path IS 'Object path of the product photo in the public catalog media bucket (NULL: none)';

--
-- Name: COLUMN paper_types.min_qty; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.paper_types.min_qty IS 'Manager minimum level: below it the item is shown as low stock';

--
-- Name: COLUMN paper_types.face_path; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.paper_types.face_path IS 'Flat upright picture of one whole sheet (public media bucket); the sketch is drawn on it. NULL = none';

--
-- Name: COLUMN paper_types.face_updated_at; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.paper_types.face_updated_at IS 'When face_path was last set';

--
-- Name: COLUMN paper_types.sheet_width_mm; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.paper_types.sheet_width_mm IS 'Real sheet width (mm) when the sheet is not its whole size; NULL = the size itself';

--
-- Name: COLUMN paper_types.sheet_height_mm; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.paper_types.sheet_height_mm IS 'Real sheet height (mm) when the sheet is not its whole size; NULL = the size itself';

--
-- Name: COLUMN paper_types.orientation; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.paper_types.orientation IS 'How the sheet lies while written on (PORTRAIT / LANDSCAPE); sheet_width_mm / sheet_height_mm are given that way round';

--
-- Name: paper_types_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.paper_types ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.paper_types_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

--
-- Name: payments; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.payments (
    id bigint NOT NULL,
    order_id bigint NOT NULL,
    type public.payment_type NOT NULL,
    amount numeric(14,0) NOT NULL,
    deposit_pct numeric(5,2),
    gateway public.payment_gateway NOT NULL,
    gateway_txn_id character varying(100),
    status public.payment_status DEFAULT 'PENDING'::public.payment_status NOT NULL,
    refund_of_id bigint,
    refund_reason text,
    confirmed_by bigint,
    confirmed_at timestamp with time zone,
    invoice_url text,
    gateway_payload jsonb,
    paid_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT chk_payment_deposit_pct CHECK (((type = 'DEPOSIT'::public.payment_type) OR (deposit_pct IS NULL))),
    CONSTRAINT chk_payment_refund_ref CHECK (((type = 'REFUND'::public.payment_type) = (refund_of_id IS NOT NULL))),
    CONSTRAINT payments_amount_check CHECK ((amount > (0)::numeric)),
    CONSTRAINT payments_deposit_pct_check CHECK (((deposit_pct > (0)::numeric) AND (deposit_pct <= (100)::numeric)))
);

--
-- Name: payments_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.payments ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.payments_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

--
-- Name: pen_types; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.pen_types (
    id bigint NOT NULL,
    code character varying(30) NOT NULL,
    name character varying(120) NOT NULL,
    category public.pen_category NOT NULL,
    stroke_width_mm numeric(4,2) NOT NULL,
    f_target_n numeric(4,2) DEFAULT 1.0 NOT NULL,
    f_min_n numeric(4,2) NOT NULL,
    f_max_n numeric(4,2) NOT NULL,
    f_hard_n numeric(4,2) NOT NULL,
    v_max_mm_s numeric(5,1) NOT NULL,
    surcharge numeric(14,0) DEFAULT 0 NOT NULL,
    stock_qty integer DEFAULT 0 NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    specs jsonb DEFAULT '{}'::jsonb NOT NULL,
    image_path text,
    image_updated_at timestamp with time zone,
    min_qty integer DEFAULT 1 NOT NULL,
    CONSTRAINT chk_pen_force_band CHECK (((f_min_n > (0)::numeric) AND (f_min_n < f_target_n) AND (f_target_n < f_max_n) AND (f_max_n < f_hard_n))),
    CONSTRAINT chk_pen_min_qty CHECK ((min_qty >= 0)),
    CONSTRAINT pen_types_f_target_n_check CHECK (((f_target_n >= 0.3) AND (f_target_n <= 2.0))),
    CONSTRAINT pen_types_stock_qty_check CHECK ((stock_qty >= 0)),
    CONSTRAINT pen_types_stroke_width_mm_check CHECK ((stroke_width_mm > (0)::numeric)),
    CONSTRAINT pen_types_surcharge_check CHECK ((surcharge >= (0)::numeric)),
    CONSTRAINT pen_types_v_max_mm_s_check CHECK ((v_max_mm_s > (0)::numeric))
);

--
-- Name: COLUMN pen_types.image_path; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.pen_types.image_path IS 'Object path of the product photo in the public catalog media bucket (NULL: none)';

--
-- Name: COLUMN pen_types.min_qty; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.pen_types.min_qty IS 'Manager minimum level: below it the item is shown as low stock';

--
-- Name: pen_types_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.pen_types ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.pen_types_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

--
-- Name: phone_otps; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.phone_otps (
    id bigint NOT NULL,
    account_id bigint NOT NULL,
    phone character varying(20) NOT NULL,
    otp_hash character varying(255) NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    attempt_count smallint DEFAULT 0 NOT NULL,
    max_attempts smallint DEFAULT 5 NOT NULL,
    used_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT chk_otp_attempts CHECK (((attempt_count >= 0) AND (attempt_count <= max_attempts))),
    CONSTRAINT chk_otp_expiry CHECK ((expires_at > created_at))
);

--
-- Name: phone_otps_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.phone_otps ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.phone_otps_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

--
-- Name: pricing_configs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.pricing_configs (
    id bigint NOT NULL,
    version integer NOT NULL,
    is_active boolean DEFAULT false NOT NULL,
    u_ot1 numeric(14,0) NOT NULL,
    u_ot2 numeric(14,0) NOT NULL,
    u_ot3 numeric(14,0) NOT NULL,
    w_min numeric(14,0) NOT NULL,
    s_ot1 numeric(14,0) NOT NULL,
    s_ot2 numeric(14,0) NOT NULL,
    s_ot3 numeric(14,0) NOT NULL,
    k_simple numeric(4,2) DEFAULT 1.0 NOT NULL,
    k_medium numeric(4,2) DEFAULT 1.3 NOT NULL,
    k_complex numeric(4,2) DEFAULT 1.6 NOT NULL,
    discount_tiers jsonb DEFAULT '[{"pct": 5, "min_qty": 10}, {"pct": 10, "min_qty": 50}, {"pct": 15, "min_qty": 100}]'::jsonb NOT NULL,
    p_min_pct numeric(5,2) DEFAULT 50 NOT NULL,
    adjust_threshold_pct numeric(5,2) DEFAULT 15 NOT NULL,
    canvas_mm_per_char numeric(6,2) DEFAULT 40 NOT NULL,
    note text,
    created_by bigint,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT chk_pricing_k CHECK (((k_simple > (0)::numeric) AND (k_simple <= k_medium) AND (k_medium <= k_complex))),
    CONSTRAINT chk_pricing_tiers CHECK ((jsonb_typeof(discount_tiers) = 'array'::text)),
    CONSTRAINT pricing_configs_adjust_threshold_pct_check CHECK ((adjust_threshold_pct >= (0)::numeric)),
    CONSTRAINT pricing_configs_p_min_pct_check CHECK (((p_min_pct > (0)::numeric) AND (p_min_pct <= (100)::numeric))),
    CONSTRAINT pricing_configs_s_ot1_check CHECK ((s_ot1 >= (0)::numeric)),
    CONSTRAINT pricing_configs_s_ot2_check CHECK ((s_ot2 >= (0)::numeric)),
    CONSTRAINT pricing_configs_s_ot3_check CHECK ((s_ot3 >= (0)::numeric)),
    CONSTRAINT pricing_configs_u_ot1_check CHECK ((u_ot1 >= (0)::numeric)),
    CONSTRAINT pricing_configs_u_ot2_check CHECK ((u_ot2 >= (0)::numeric)),
    CONSTRAINT pricing_configs_u_ot3_check CHECK ((u_ot3 >= (0)::numeric)),
    CONSTRAINT pricing_configs_w_min_check CHECK ((w_min >= (0)::numeric))
);

--
-- Name: pricing_configs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.pricing_configs ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.pricing_configs_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

--
-- Name: product_certificates; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.product_certificates (
    id bigint NOT NULL,
    order_id bigint NOT NULL,
    code character varying(9) NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT product_certificates_code_check CHECK (((code)::text ~ '^[2-9A-HJKMNP-Z]{4}-[2-9A-HJKMNP-Z]{4}$'::text))
);

--
-- Name: product_certificates_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.product_certificates_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: product_certificates_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.product_certificates_id_seq OWNED BY public.product_certificates.id;

--
-- Name: product_photos; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.product_photos (
    id bigint NOT NULL,
    order_id bigint NOT NULL,
    job_id bigint NOT NULL,
    uploaded_by bigint NOT NULL,
    kind public.photo_kind NOT NULL,
    url text NOT NULL,
    overlay_url text,
    qc_result public.qc_result,
    qc_note text,
    deleted_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

--
-- Name: product_photos_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.product_photos ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.product_photos_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

--
-- Name: production_jobs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.production_jobs (
    id bigint NOT NULL,
    order_id bigint NOT NULL,
    sketch_id bigint NOT NULL,
    robot_id bigint,
    technician_id bigint NOT NULL,
    scheduled_by bigint NOT NULL,
    status public.job_status DEFAULT 'SCHEDULED'::public.job_status NOT NULL,
    is_rewrite boolean DEFAULT false NOT NULL,
    slot_start timestamp with time zone NOT NULL,
    slot_end timestamp with time zone NOT NULL,
    estimated_duration_min integer NOT NULL,
    package_uri text,
    package_hash character(64),
    packaged_at timestamp with time zone,
    downloaded_at timestamp with time zone,
    simulation_passed boolean,
    simulation_report jsonb,
    progress_pct numeric(5,2) DEFAULT 0,
    started_at timestamp with time zone,
    finished_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    snapshot_id bigint,
    copies integer,
    copies_rejected integer,
    start_exception jsonb,
    late_reminded_at timestamp with time zone,
    late_alerted_at timestamp with time zone,
    missed_at timestamp with time zone,
    overrun_alerted_at timestamp with time zone,
    CONSTRAINT chk_job_copies CHECK ((copies >= 1)),
    CONSTRAINT chk_job_copies_rejected CHECK (((copies_rejected >= 1) AND ((copies IS NULL) OR (copies_rejected <= copies)))),
    CONSTRAINT chk_job_robot_before_prepare CHECK (((robot_id IS NOT NULL) OR (status = ANY (ARRAY['SCHEDULED'::public.job_status, 'CANCELLED'::public.job_status])))),
    CONSTRAINT chk_job_run_requires_sim CHECK (((status <> ALL (ARRAY['WRITING'::public.job_status, 'PAUSED'::public.job_status, 'WRITTEN'::public.job_status, 'PHOTO_UPLOADED'::public.job_status, 'DONE'::public.job_status])) OR (simulation_passed IS TRUE))),
    CONSTRAINT chk_job_slot CHECK ((slot_end > slot_start)),
    CONSTRAINT production_jobs_estimated_duration_min_check CHECK ((estimated_duration_min > 0)),
    CONSTRAINT production_jobs_progress_pct_check CHECK (((progress_pct >= (0)::numeric) AND (progress_pct <= (100)::numeric)))
);

--
-- Name: COLUMN production_jobs.robot_id; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.production_jobs.robot_id IS 'NULL until the technician picks one of their robots (only while SCHEDULED)';

--
-- Name: COLUMN production_jobs.copies; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.production_jobs.copies IS 'Copies this job writes; NULL = the whole order';

--
-- Name: COLUMN production_jobs.copies_rejected; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.production_jobs.copies_rejected IS 'Copies rejected by the technician QC, written again by the next job; NULL = no count';

--
-- Name: COLUMN production_jobs.start_exception; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.production_jobs.start_exception IS 'Started off schedule: kinds, reason, planned slot; NULL = as planned';

--
-- Name: COLUMN production_jobs.missed_at; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.production_jobs.missed_at IS 'The slot passed without a start; the Manager must reschedule';

--
-- Name: production_jobs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.production_jobs ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.production_jobs_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

--
-- Name: production_snapshots; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.production_snapshots (
    id bigint NOT NULL,
    package_id uuid NOT NULL,
    order_id bigint NOT NULL,
    sketch_id bigint NOT NULL,
    quotation_id bigint,
    payment_id bigint,
    schema_version character varying(40) NOT NULL,
    payload text NOT NULL,
    payload_sha256 character(64) NOT NULL,
    signature text NOT NULL,
    key_id character varying(40) NOT NULL,
    created_by bigint,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    revoked_at timestamp with time zone,
    revoked_reason text,
    CONSTRAINT chk_snapshot_revoke CHECK (((revoked_at IS NULL) = (revoked_reason IS NULL))),
    CONSTRAINT chk_snapshot_sha256 CHECK ((payload_sha256 ~ '^[0-9a-f]{64}$'::text))
);

--
-- Name: production_snapshots_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.production_snapshots_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: production_snapshots_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.production_snapshots_id_seq OWNED BY public.production_snapshots.id;

--
-- Name: quality_evaluations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.quality_evaluations (
    id bigint NOT NULL,
    photo_id bigint NOT NULL,
    job_id bigint NOT NULL,
    order_id bigint NOT NULL,
    sketch_id bigint,
    page_no smallint DEFAULT 1 NOT NULL,
    method character varying(30) NOT NULL,
    verdict character varying(14) NOT NULL,
    metrics jsonb NOT NULL,
    overlay_path text,
    created_by bigint NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT quality_evaluations_page_no_check CHECK ((page_no >= 1)),
    CONSTRAINT quality_evaluations_verdict_check CHECK (((verdict)::text = ANY (ARRAY[('PASS'::character varying)::text, ('NEEDS_REVIEW'::character varying)::text, ('FAIL'::character varying)::text])))
);

--
-- Name: quality_evaluations_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.quality_evaluations_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: quality_evaluations_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.quality_evaluations_id_seq OWNED BY public.quality_evaluations.id;

--
-- Name: quotations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.quotations (
    id bigint NOT NULL,
    order_id bigint NOT NULL,
    version integer NOT NULL,
    sketch_id bigint NOT NULL,
    pricing_config_id bigint NOT NULL,
    created_by bigint NOT NULL,
    status public.quotation_status DEFAULT 'DRAFT'::public.quotation_status NOT NULL,
    line_items jsonb NOT NULL,
    chosen_option smallint,
    char_count integer NOT NULL,
    quantity integer NOT NULL,
    complexity public.complexity_level NOT NULL,
    computed_total numeric(14,0) NOT NULL,
    adjusted_total numeric(14,0),
    adjustment_pct numeric(6,2) GENERATED ALWAYS AS (
CASE
    WHEN ((adjusted_total IS NULL) OR (computed_total = (0)::numeric)) THEN NULL::numeric
    ELSE round((((adjusted_total - computed_total) * 100.0) / computed_total), 2)
END) STORED,
    adjustment_reason text,
    adjustment_status public.adjustment_status DEFAULT 'NONE'::public.adjustment_status NOT NULL,
    approved_by bigint,
    approved_at timestamp with time zone,
    final_total numeric(14,0) GENERATED ALWAYS AS (COALESCE(adjusted_total, computed_total)) STORED,
    min_deposit_pct numeric(5,2) NOT NULL,
    price_snapshot jsonb NOT NULL,
    eta date,
    file_url text,
    sent_at timestamp with time zone,
    valid_until timestamp with time zone,
    customer_responded_at timestamp with time zone,
    customer_note text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    revision_reason text,
    CONSTRAINT chk_quote_adjust_reason CHECK (((adjusted_total IS NULL) OR (adjustment_reason IS NOT NULL))),
    CONSTRAINT chk_quote_sent_validity CHECK (((sent_at IS NULL) OR (valid_until > sent_at))),
    CONSTRAINT quotations_adjusted_total_check CHECK ((adjusted_total >= (0)::numeric)),
    CONSTRAINT quotations_char_count_check CHECK ((char_count >= 0)),
    CONSTRAINT quotations_computed_total_check CHECK ((computed_total >= (0)::numeric)),
    CONSTRAINT quotations_line_items_check CHECK ((jsonb_typeof(line_items) = 'array'::text)),
    CONSTRAINT quotations_min_deposit_pct_check CHECK (((min_deposit_pct > (0)::numeric) AND (min_deposit_pct <= (100)::numeric))),
    CONSTRAINT quotations_quantity_check CHECK ((quantity >= 1)),
    CONSTRAINT quotations_version_check CHECK ((version >= 1))
);

--
-- Name: quotations_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.quotations ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.quotations_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

--
-- Name: review_photos; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.review_photos (
    id bigint NOT NULL,
    review_id bigint NOT NULL,
    url text NOT NULL,
    sort_order smallint DEFAULT 0 NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

--
-- Name: review_photos_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.review_photos ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.review_photos_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

--
-- Name: reviews; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.reviews (
    id bigint NOT NULL,
    order_id bigint NOT NULL,
    customer_id bigint NOT NULL,
    rating smallint NOT NULL,
    comment text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    hidden_at timestamp with time zone,
    CONSTRAINT reviews_rating_check CHECK (((rating >= 1) AND (rating <= 5)))
);

--
-- Name: reviews_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.reviews ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.reviews_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

--
-- Name: robot_agents; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.robot_agents (
    id bigint NOT NULL,
    robot_id bigint NOT NULL,
    key_hash character(64) NOT NULL,
    key_prefix character varying(12) NOT NULL,
    created_by bigint NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    revoked_at timestamp with time zone,
    last_seen_at timestamp with time zone,
    kind character varying(8) DEFAULT 'MANAGER'::character varying NOT NULL,
    account_id bigint,
    instance_id character varying(64),
    expires_at timestamp with time zone,
    auth_session_id uuid,
    CONSTRAINT chk_robot_agents_kind CHECK (((((kind)::text = 'MANAGER'::text) AND (account_id IS NULL) AND (instance_id IS NULL)) OR (((kind)::text = 'SESSION'::text) AND (account_id IS NOT NULL) AND (instance_id IS NOT NULL) AND (expires_at IS NOT NULL))))
);

--
-- Name: COLUMN robot_agents.auth_session_id; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.robot_agents.auth_session_id IS 'Login session (auth_sessions.id) that asked for this SESSION key: REAL motion commands are accepted only from it (D03 / 1a). NULL for Manager keys and keys issued before 0035';

--
-- Name: robot_agents_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.robot_agents_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: robot_agents_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.robot_agents_id_seq OWNED BY public.robot_agents.id;

--
-- Name: robot_alerts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.robot_alerts (
    id bigint NOT NULL,
    robot_id bigint NOT NULL,
    job_id bigint,
    run_id bigint,
    code character varying(40) NOT NULL,
    level smallint NOT NULL,
    title_vi text NOT NULL,
    action_vi text NOT NULL,
    estop_advised boolean DEFAULT false NOT NULL,
    details jsonb,
    occurrences integer DEFAULT 1 NOT NULL,
    raised_at timestamp with time zone DEFAULT now() NOT NULL,
    last_raised_at timestamp with time zone DEFAULT now() NOT NULL,
    emailed_at timestamp with time zone,
    acknowledged_by bigint,
    acknowledged_at timestamp with time zone,
    resolved_by bigint,
    resolved_at timestamp with time zone,
    resolution_note text,
    CONSTRAINT chk_alert_ack_pair CHECK (((acknowledged_by IS NULL) = (acknowledged_at IS NULL))),
    CONSTRAINT chk_alert_level4_is_estop CHECK (((level = 4) = estop_advised)),
    CONSTRAINT robot_alerts_level_check CHECK (((level >= 1) AND (level <= 4))),
    CONSTRAINT robot_alerts_occurrences_check CHECK ((occurrences >= 1))
);

--
-- Name: robot_alerts_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.robot_alerts ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.robot_alerts_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

--
-- Name: robot_commands; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.robot_commands (
    id uuid NOT NULL,
    robot_id bigint NOT NULL,
    job_id bigint,
    kind character varying(20) NOT NULL,
    params jsonb DEFAULT '{}'::jsonb NOT NULL,
    status character varying(10) DEFAULT 'PENDING'::character varying NOT NULL,
    result jsonb,
    error_code character varying(40),
    error_message text,
    idempotency_key character varying(80),
    created_by bigint NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    delivered_at timestamp with time zone,
    finished_at timestamp with time zone,
    CONSTRAINT chk_robot_command_kind CHECK (((kind)::text = ANY (ARRAY[('LOAD'::character varying)::text, ('PREFLIGHT'::character varying)::text, ('DRY_RUN'::character varying)::text, ('RUN'::character varying)::text, ('PAUSE'::character varying)::text, ('RESUME'::character varying)::text, ('STOP'::character varying)::text, ('PAPER_CHANGED'::character varying)::text, ('IDENTIFY'::character varying)::text, ('ALIGN_START'::character varying)::text]))),
    CONSTRAINT chk_robot_command_status CHECK (((status)::text = ANY (ARRAY[('PENDING'::character varying)::text, ('DELIVERED'::character varying)::text, ('DONE'::character varying)::text, ('FAILED'::character varying)::text, ('EXPIRED'::character varying)::text, ('CANCELLED'::character varying)::text])))
);

--
-- Name: robot_runs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.robot_runs (
    id bigint NOT NULL,
    run_id character varying(40) NOT NULL,
    job_id bigint NOT NULL,
    robot_id bigint NOT NULL,
    mode character varying(10) NOT NULL,
    dry_run boolean DEFAULT false NOT NULL,
    started_at timestamp with time zone DEFAULT now() NOT NULL,
    ended_at timestamp with time zone,
    result character varying(20),
    completed_strokes integer DEFAULT 0 NOT NULL,
    total_strokes integer DEFAULT 0 NOT NULL,
    plan_digest character varying(64),
    authorized_by bigint,
    authorized_at timestamp with time zone,
    agent_version character varying(30),
    robot_info jsonb,
    summary jsonb,
    created_by bigint NOT NULL,
    CONSTRAINT chk_run_ended CHECK (((ended_at IS NULL) OR (ended_at >= started_at))),
    CONSTRAINT chk_run_progress CHECK (((total_strokes = 0) OR (completed_strokes <= total_strokes))),
    CONSTRAINT chk_run_real_authorized CHECK ((((mode)::text <> 'REAL'::text) OR (authorized_by IS NOT NULL) OR (NOT ((result)::text IS DISTINCT FROM 'REFUSED'::text)))),
    CONSTRAINT robot_runs_completed_strokes_check CHECK ((completed_strokes >= 0)),
    CONSTRAINT robot_runs_mode_check CHECK (((mode)::text = ANY (ARRAY[('MOCK'::character varying)::text, ('SIM'::character varying)::text, ('REAL'::character varying)::text]))),
    CONSTRAINT robot_runs_result_check CHECK (((result)::text = ANY (ARRAY[('DONE'::character varying)::text, ('STOPPED'::character varying)::text, ('FAULT'::character varying)::text, ('UNKNOWN'::character varying)::text, ('DRY_RUN_DONE'::character varying)::text, ('REFUSED'::character varying)::text]))),
    CONSTRAINT robot_runs_total_strokes_check CHECK ((total_strokes >= 0))
);

--
-- Name: robot_runs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.robot_runs ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.robot_runs_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

--
-- Name: robots; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.robots (
    id bigint NOT NULL,
    code character varying(30) NOT NULL,
    robot_type character varying(50) DEFAULT 'FAIRINO_FR3'::character varying NOT NULL,
    station character varying(50),
    status public.robot_status DEFAULT 'AVAILABLE'::public.robot_status NOT NULL,
    is_simulated boolean DEFAULT false NOT NULL,
    supported_pen_categories public.pen_category[],
    note text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    controller_version character varying(60),
    firmware_version character varying(80),
    sdk_version character varying(60),
    agent_version character varying(30),
    connection_state character varying(10) DEFAULT 'UNKNOWN'::character varying NOT NULL,
    last_seen_at timestamp with time zone,
    last_mode character varying(10),
    CONSTRAINT chk_robots_connection_state CHECK (((connection_state)::text = ANY (ARRAY[('ONLINE'::character varying)::text, ('OFFLINE'::character varying)::text, ('UNKNOWN'::character varying)::text]))),
    CONSTRAINT chk_robots_last_mode CHECK (((last_mode IS NULL) OR ((last_mode)::text = ANY (ARRAY[('MOCK'::character varying)::text, ('SIM'::character varying)::text, ('REAL'::character varying)::text]))))
);

--
-- Name: robots_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.robots ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.robots_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

--
-- Name: roles; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.roles (
    id smallint NOT NULL,
    code character varying(30) NOT NULL,
    name character varying(100) NOT NULL,
    description text
);

--
-- Name: shipments; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.shipments (
    id bigint NOT NULL,
    order_id bigint NOT NULL,
    carrier public.carrier NOT NULL,
    service_code character varying(30),
    waybill_code character varying(60),
    fee numeric(14,0) NOT NULL,
    is_fallback_fee boolean DEFAULT false NOT NULL,
    package_type character varying(20),
    weight_g integer,
    to_address jsonb NOT NULL,
    status public.shipment_status DEFAULT 'CREATED'::public.shipment_status NOT NULL,
    carrier_status_raw character varying(60),
    label_url text,
    created_by bigint,
    picked_up_at timestamp with time zone,
    delivered_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT shipments_fee_check CHECK ((fee >= (0)::numeric)),
    CONSTRAINT shipments_package_type_check CHECK (((package_type)::text = ANY (ARRAY[('FLAT_BOX_A5'::character varying)::text, ('FLAT_BOX_A4'::character varying)::text, ('TUBE'::character varying)::text]))),
    CONSTRAINT shipments_weight_g_check CHECK ((weight_g > 0))
);

--
-- Name: shipments_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.shipments ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.shipments_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

--
-- Name: showcase_posts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.showcase_posts (
    id bigint NOT NULL,
    image_url text NOT NULL,
    title character varying(200) NOT NULL,
    description text,
    order_type public.order_type,
    posted_by bigint NOT NULL,
    is_visible boolean DEFAULT true NOT NULL,
    sort_order integer DEFAULT 0 NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    order_id bigint,
    source_photo_id bigint
);

--
-- Name: COLUMN showcase_posts.order_id; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.showcase_posts.order_id IS 'Order the picture comes from (null = image uploaded by the Staff); shown only while orders.showcase_consent is true';

--
-- Name: COLUMN showcase_posts.source_photo_id; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.showcase_posts.source_photo_id IS 'Product photo the picture was copied from';

--
-- Name: showcase_posts_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.showcase_posts ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.showcase_posts_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

--
-- Name: sketch_approvals; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.sketch_approvals (
    id bigint NOT NULL,
    order_id bigint NOT NULL,
    quotation_id bigint NOT NULL,
    sketch_id bigint NOT NULL,
    sketch_version integer NOT NULL,
    sketch_content_hash character(64),
    image_paths text[] DEFAULT '{}'::text[] NOT NULL,
    customer_id bigint NOT NULL,
    chosen_option integer NOT NULL,
    total numeric(14,0) NOT NULL,
    ip character varying(64),
    approved_at timestamp with time zone DEFAULT now() NOT NULL
);

--
-- Name: sketch_approvals_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.sketch_approvals_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: sketch_approvals_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.sketch_approvals_id_seq OWNED BY public.sketch_approvals.id;

--
-- Name: sketch_regions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.sketch_regions (
    id bigint NOT NULL,
    sketch_id bigint NOT NULL,
    page_no integer NOT NULL,
    region_no integer NOT NULL,
    x0 numeric(7,2) NOT NULL,
    y0 numeric(7,2) NOT NULL,
    x1 numeric(7,2) NOT NULL,
    y1 numeric(7,2) NOT NULL,
    stroke_start integer NOT NULL,
    stroke_end integer NOT NULL,
    label character varying(10) NOT NULL,
    confidence numeric(4,3),
    metrics jsonb,
    text text,
    source character varying(10) DEFAULT 'AUTO'::character varying NOT NULL,
    note text,
    edited_by bigint,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT chk_sketch_region_strokes CHECK ((stroke_end >= stroke_start)),
    CONSTRAINT sketch_regions_confidence_check CHECK (((confidence >= (0)::numeric) AND (confidence <= (1)::numeric))),
    CONSTRAINT sketch_regions_label_check CHECK (((label)::text = ANY (ARRAY[('ORIGINAL'::character varying)::text, ('RESTORED'::character varying)::text, ('INFERRED'::character varying)::text]))),
    CONSTRAINT sketch_regions_page_no_check CHECK ((page_no >= 1)),
    CONSTRAINT sketch_regions_region_no_check CHECK ((region_no >= 1)),
    CONSTRAINT sketch_regions_source_check CHECK (((source)::text = ANY (ARRAY[('AUTO'::character varying)::text, ('STAFF'::character varying)::text, ('CUSTOMER'::character varying)::text, ('AI'::character varying)::text]))),
    CONSTRAINT sketch_regions_stroke_start_check CHECK ((stroke_start >= 0))
);

--
-- Name: sketch_regions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.sketch_regions_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: sketch_regions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.sketch_regions_id_seq OWNED BY public.sketch_regions.id;

--
-- Name: sketch_revisions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.sketch_revisions (
    id bigint NOT NULL,
    order_id bigint NOT NULL,
    parent_id bigint,
    seq integer NOT NULL,
    author character varying(10) NOT NULL,
    actor_id bigint,
    tool_name character varying(40),
    provider character varying(20),
    model character varying(80),
    note character varying(300),
    operation jsonb,
    geometry_uri text NOT NULL,
    geometry_hash character(64) NOT NULL,
    inputs_hash character(64),
    metrics jsonb,
    validation jsonb,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    inputs_snapshot jsonb,
    CONSTRAINT chk_sketch_rev_tool CHECK ((((author)::text <> 'AI'::text) OR (tool_name IS NOT NULL))),
    CONSTRAINT sketch_revisions_author_check CHECK (((author)::text = ANY (ARRAY[('ENGINE'::character varying)::text, ('CUSTOMER'::character varying)::text, ('AI'::character varying)::text, ('STAFF'::character varying)::text]))),
    CONSTRAINT sketch_revisions_seq_check CHECK ((seq >= 1))
);

--
-- Name: COLUMN sketch_revisions.inputs_snapshot; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.sketch_revisions.inputs_snapshot IS 'V2 Phase D: order text / layout / canvas / materials this revision was drawn from (NULL = before 0026)';

--
-- Name: sketch_revisions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.sketch_revisions_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: sketch_revisions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.sketch_revisions_id_seq OWNED BY public.sketch_revisions.id;

--
-- Name: sketches; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.sketches (
    id bigint NOT NULL,
    order_id bigint NOT NULL,
    version integer NOT NULL,
    created_by bigint NOT NULL,
    trajectory_uri text NOT NULL,
    preview_url text,
    similarity_score numeric(5,2),
    suggested_complexity public.complexity_level,
    estimated_writing_sec integer,
    total_stroke_mm numeric(12,2),
    pen_lift_count integer,
    approach_note text,
    content_hash character(64),
    is_final boolean DEFAULT false NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    image_urls text[] DEFAULT '{}'::text[] NOT NULL,
    render_profile_id bigint,
    watermark jsonb,
    source_revision_id bigint,
    document_uri text,
    geometry_hash character varying(64),
    CONSTRAINT sketches_estimated_writing_sec_check CHECK ((estimated_writing_sec >= 0)),
    CONSTRAINT sketches_pen_lift_count_check CHECK ((pen_lift_count >= 0)),
    CONSTRAINT sketches_similarity_score_check CHECK (((similarity_score >= (0)::numeric) AND (similarity_score <= (100)::numeric))),
    CONSTRAINT sketches_total_stroke_mm_check CHECK ((total_stroke_mm >= (0)::numeric)),
    CONSTRAINT sketches_version_check CHECK ((version >= 1))
);

--
-- Name: COLUMN sketches.document_uri; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.sketches.document_uri IS 'V2 Phase H: vhrs-sketch/2 document of this version (NULL = saved before 0025, derived from the trajectory)';

--
-- Name: COLUMN sketches.geometry_hash; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.sketches.geometry_hash IS 'V2 Phase H: sketch_geometry.geometry_hash of the document (strokes without the U8 line)';

--
-- Name: sketches_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.sketches ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.sketches_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

--
-- Name: status_histories; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.status_histories (
    id bigint NOT NULL,
    order_id bigint NOT NULL,
    job_id bigint,
    state_type public.state_type NOT NULL,
    from_status character varying(30),
    to_status character varying(30),
    old_eta date,
    new_eta date,
    reason text,
    actor_id bigint,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT chk_history_payload CHECK ((((state_type = 'ETA'::public.state_type) AND (new_eta IS NOT NULL) AND (reason IS NOT NULL)) OR ((state_type <> 'ETA'::public.state_type) AND (to_status IS NOT NULL))))
);

--
-- Name: status_histories_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.status_histories ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.status_histories_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

--
-- Name: stock_movements; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.stock_movements (
    id bigint NOT NULL,
    kind character varying(10) NOT NULL,
    item_kind character varying(5) NOT NULL,
    item_id bigint NOT NULL,
    quantity integer NOT NULL,
    stock_after integer NOT NULL,
    shortfall integer DEFAULT 0 NOT NULL,
    job_id bigint,
    receipt_id bigint,
    actor_id bigint,
    reason text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT chk_stock_move_links CHECK (((((kind)::text = 'RECEIPT'::text) AND (receipt_id IS NOT NULL)) OR (((kind)::text = ANY (ARRAY[('ISSUE'::character varying)::text, ('RETURN'::character varying)::text])) AND (job_id IS NOT NULL)) OR ((kind)::text = 'ADJUST'::text))),
    CONSTRAINT chk_stock_move_sign CHECK (((((kind)::text = ANY (ARRAY[('RECEIPT'::character varying)::text, ('RETURN'::character varying)::text])) AND (quantity > 0)) OR (((kind)::text = 'ISSUE'::text) AND (quantity < 0)) OR ((kind)::text = 'ADJUST'::text))),
    CONSTRAINT stock_movements_item_kind_check CHECK (((item_kind)::text = ANY (ARRAY[('PAPER'::character varying)::text, ('PEN'::character varying)::text, ('INK'::character varying)::text]))),
    CONSTRAINT stock_movements_kind_check CHECK (((kind)::text = ANY (ARRAY[('RECEIPT'::character varying)::text, ('ISSUE'::character varying)::text, ('RETURN'::character varying)::text, ('ADJUST'::character varying)::text]))),
    CONSTRAINT stock_movements_quantity_check CHECK ((quantity <> 0)),
    CONSTRAINT stock_movements_shortfall_check CHECK ((shortfall >= 0)),
    CONSTRAINT stock_movements_stock_after_check CHECK ((stock_after >= 0))
);

--
-- Name: TABLE stock_movements; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.stock_movements IS 'Append-only stock ledger: every change of stock_qty of a paper, pen or ink';

--
-- Name: COLUMN stock_movements.shortfall; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.stock_movements.shortfall IS 'Units that were missing when an over-use at Writing done could not be covered (stock floored at 0)';

--
-- Name: stock_movements_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.stock_movements_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: stock_movements_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.stock_movements_id_seq OWNED BY public.stock_movements.id;

--
-- Name: stock_receipts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.stock_receipts (
    id bigint NOT NULL,
    code character varying(20),
    supplier character varying(200),
    received_on date DEFAULT CURRENT_DATE NOT NULL,
    note text,
    client_ref character varying(64),
    created_by bigint,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

--
-- Name: TABLE stock_receipts; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.stock_receipts IS 'Goods receipt entered by the Manager (NK-xxxx); its lines are RECEIPT rows of stock_movements';

--
-- Name: stock_receipts_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.stock_receipts_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: stock_receipts_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.stock_receipts_id_seq OWNED BY public.stock_receipts.id;

--
-- Name: stroke_workers; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.stroke_workers (
    name character varying(80) NOT NULL,
    model_revision character varying(64) NOT NULL,
    device character varying(80),
    first_seen_at timestamp with time zone DEFAULT now() NOT NULL,
    last_seen_at timestamp with time zone DEFAULT now() NOT NULL
);

--
-- Name: TABLE stroke_workers; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.stroke_workers IS 'GPU machines that take writing_orders jobs and when each was last heard from';

--
-- Name: studio_drafts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.studio_drafts (
    id bigint NOT NULL,
    customer_id bigint NOT NULL,
    mode character varying(10) NOT NULL,
    status character varying(10) DEFAULT 'OPEN'::character varying NOT NULL,
    title character varying(150),
    current_revision_id bigint,
    order_id bigint,
    flags jsonb DEFAULT '[]'::jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    submitted_at timestamp with time zone,
    CONSTRAINT chk_studio_submitted CHECK ((((status)::text <> 'SUBMITTED'::text) OR (submitted_at IS NOT NULL))),
    CONSTRAINT studio_drafts_mode_check CHECK (((mode)::text = ANY (ARRAY[('TEXT'::character varying)::text, ('RESTORE'::character varying)::text]))),
    CONSTRAINT studio_drafts_status_check CHECK (((status)::text = ANY (ARRAY[('OPEN'::character varying)::text, ('SUBMITTED'::character varying)::text, ('ABANDONED'::character varying)::text])))
);

--
-- Name: studio_drafts_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.studio_drafts_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: studio_drafts_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.studio_drafts_id_seq OWNED BY public.studio_drafts.id;

--
-- Name: studio_revisions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.studio_revisions (
    id bigint NOT NULL,
    draft_id bigint NOT NULL,
    parent_id bigint,
    seq integer NOT NULL,
    content jsonb NOT NULL,
    author character varying(10) NOT NULL,
    tool_name character varying(40),
    note character varying(200),
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT chk_studio_rev_tool CHECK ((((author)::text <> 'AI'::text) OR (tool_name IS NOT NULL))),
    CONSTRAINT studio_revisions_author_check CHECK (((author)::text = ANY (ARRAY[('CUSTOMER'::character varying)::text, ('AI'::character varying)::text]))),
    CONSTRAINT studio_revisions_seq_check CHECK ((seq >= 1))
);

--
-- Name: studio_revisions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.studio_revisions_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: studio_revisions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.studio_revisions_id_seq OWNED BY public.studio_revisions.id;

--
-- Name: system_settings; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.system_settings (
    key character varying(60) NOT NULL,
    value jsonb NOT NULL,
    description text,
    updated_by bigint,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);

--
-- Name: technician_robots; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.technician_robots (
    robot_id bigint NOT NULL,
    technician_id bigint NOT NULL,
    assigned_by bigint,
    assigned_at timestamp with time zone DEFAULT now() NOT NULL
);

--
-- Name: TABLE technician_robots; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.technician_robots IS 'Fixed robot assignment: each robot belongs to at most one Technical Staff (Manager sets it)';

--
-- Name: templates; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.templates (
    id bigint NOT NULL,
    code character varying(40) NOT NULL,
    name character varying(150) NOT NULL,
    kind public.template_kind NOT NULL,
    font_uri text NOT NULL,
    preview_url text,
    is_active boolean DEFAULT true NOT NULL,
    created_by bigint,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);

--
-- Name: templates_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.templates ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.templates_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

--
-- Name: v_customer_drafts; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_customer_drafts AS
SELECT
    NULL::bigint AS id,
    NULL::character varying(20) AS code,
    NULL::bigint AS customer_id,
    NULL::public.order_type AS order_type,
    NULL::integer AS quantity,
    NULL::bigint AS paper_type_id,
    NULL::bigint AS pen_type_id,
    NULL::bigint AS ink_color_id,
    NULL::timestamp with time zone AS last_saved_at,
    NULL::bigint AS input_count;

--
-- Name: v_order_eta_postponement; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_order_eta_postponement AS
 SELECT order_id,
    sum(GREATEST((new_eta - old_eta), 0)) AS total_postponed_days,
    (sum(GREATEST((new_eta - old_eta), 0)) > 7) AS can_cancel_full_refund
   FROM public.status_histories
  WHERE ((state_type = 'ETA'::public.state_type) AND (old_eta IS NOT NULL))
  GROUP BY order_id;

--
-- Name: writing_orders; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.writing_orders (
    id bigint NOT NULL,
    sketch_id bigint NOT NULL,
    source_sha256 character varying(64) NOT NULL,
    model_name character varying(80) NOT NULL,
    model_revision character varying(64) NOT NULL,
    status character varying(10) DEFAULT 'PENDING'::character varying NOT NULL,
    attempts integer DEFAULT 0 NOT NULL,
    worker_name character varying(80),
    lease_token character varying(64),
    lease_until timestamp with time zone,
    result jsonb,
    ink_uri text,
    stats jsonb,
    error text,
    applied_sketch_id bigint,
    adopted_sketch_id bigint,
    queued_at timestamp with time zone DEFAULT now() NOT NULL,
    started_at timestamp with time zone,
    finished_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT writing_orders_status_check CHECK (((status)::text = ANY (ARRAY[('PENDING'::character varying)::text, ('RUNNING'::character varying)::text, ('READY'::character varying)::text, ('FAILED'::character varying)::text, ('CANCELLED'::character varying)::text])))
);

--
-- Name: TABLE writing_orders; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.writing_orders IS 'Jobs for the GPU machine: the order and direction a person writes the strokes of a sketch version in (InkSight); the answer names strokes by id and holds no coordinates';

--
-- Name: writing_orders_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.writing_orders_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: writing_orders_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.writing_orders_id_seq OWNED BY public.writing_orders.id;

--
-- Name: ai_chat_consents id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_chat_consents ALTER COLUMN id SET DEFAULT nextval('public.ai_chat_consents_id_seq'::regclass);

--
-- Name: ai_messages id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_messages ALTER COLUMN id SET DEFAULT nextval('public.ai_messages_id_seq'::regclass);

--
-- Name: ai_proposals id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_proposals ALTER COLUMN id SET DEFAULT nextval('public.ai_proposals_id_seq'::regclass);

--
-- Name: ai_sessions id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_sessions ALTER COLUMN id SET DEFAULT nextval('public.ai_sessions_id_seq'::regclass);

--
-- Name: ai_tool_calls id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_tool_calls ALTER COLUMN id SET DEFAULT nextval('public.ai_tool_calls_id_seq'::regclass);

--
-- Name: gripper_calibrations id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.gripper_calibrations ALTER COLUMN id SET DEFAULT nextval('public.gripper_calibrations_id_seq'::regclass);

--
-- Name: handwriting_style_pages id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.handwriting_style_pages ALTER COLUMN id SET DEFAULT nextval('public.handwriting_style_pages_id_seq'::regclass);

--
-- Name: htr_readings id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.htr_readings ALTER COLUMN id SET DEFAULT nextval('public.htr_readings_id_seq'::regclass);

--
-- Name: material_profiles id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_profiles ALTER COLUMN id SET DEFAULT nextval('public.material_profiles_id_seq'::regclass);

--
-- Name: paper_positions id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.paper_positions ALTER COLUMN id SET DEFAULT nextval('public.paper_positions_id_seq'::regclass);

--
-- Name: product_certificates id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_certificates ALTER COLUMN id SET DEFAULT nextval('public.product_certificates_id_seq'::regclass);

--
-- Name: production_snapshots id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_snapshots ALTER COLUMN id SET DEFAULT nextval('public.production_snapshots_id_seq'::regclass);

--
-- Name: quality_evaluations id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quality_evaluations ALTER COLUMN id SET DEFAULT nextval('public.quality_evaluations_id_seq'::regclass);

--
-- Name: robot_agents id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.robot_agents ALTER COLUMN id SET DEFAULT nextval('public.robot_agents_id_seq'::regclass);

--
-- Name: sketch_approvals id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sketch_approvals ALTER COLUMN id SET DEFAULT nextval('public.sketch_approvals_id_seq'::regclass);

--
-- Name: sketch_regions id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sketch_regions ALTER COLUMN id SET DEFAULT nextval('public.sketch_regions_id_seq'::regclass);

--
-- Name: sketch_revisions id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sketch_revisions ALTER COLUMN id SET DEFAULT nextval('public.sketch_revisions_id_seq'::regclass);

--
-- Name: stock_movements id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stock_movements ALTER COLUMN id SET DEFAULT nextval('public.stock_movements_id_seq'::regclass);

--
-- Name: stock_receipts id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stock_receipts ALTER COLUMN id SET DEFAULT nextval('public.stock_receipts_id_seq'::regclass);

--
-- Name: studio_drafts id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.studio_drafts ALTER COLUMN id SET DEFAULT nextval('public.studio_drafts_id_seq'::regclass);

--
-- Name: studio_revisions id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.studio_revisions ALTER COLUMN id SET DEFAULT nextval('public.studio_revisions_id_seq'::regclass);

--
-- Name: writing_orders id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.writing_orders ALTER COLUMN id SET DEFAULT nextval('public.writing_orders_id_seq'::regclass);

--
-- Name: accounts accounts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.accounts
    ADD CONSTRAINT accounts_pkey PRIMARY KEY (id);

--
-- Name: ai_chat_consents ai_chat_consents_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_chat_consents
    ADD CONSTRAINT ai_chat_consents_pkey PRIMARY KEY (id);

--
-- Name: ai_messages ai_messages_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_messages
    ADD CONSTRAINT ai_messages_pkey PRIMARY KEY (id);

--
-- Name: ai_proposals ai_proposals_message_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_proposals
    ADD CONSTRAINT ai_proposals_message_id_key UNIQUE (message_id);

--
-- Name: ai_proposals ai_proposals_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_proposals
    ADD CONSTRAINT ai_proposals_pkey PRIMARY KEY (id);

--
-- Name: ai_sessions ai_sessions_draft_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_sessions
    ADD CONSTRAINT ai_sessions_draft_id_key UNIQUE (draft_id);

--
-- Name: ai_sessions ai_sessions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_sessions
    ADD CONSTRAINT ai_sessions_pkey PRIMARY KEY (id);

--
-- Name: ai_tool_calls ai_tool_calls_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_tool_calls
    ADD CONSTRAINT ai_tool_calls_pkey PRIMARY KEY (id);

--
-- Name: alembic_version alembic_version_pkc; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.alembic_version
    ADD CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num);

--
-- Name: alert_catalog alert_catalog_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.alert_catalog
    ADD CONSTRAINT alert_catalog_pkey PRIMARY KEY (code);

--
-- Name: audit_logs audit_logs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_logs
    ADD CONSTRAINT audit_logs_pkey PRIMARY KEY (id);

--
-- Name: auth_sessions auth_sessions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.auth_sessions
    ADD CONSTRAINT auth_sessions_pkey PRIMARY KEY (id);

--
-- Name: calibrations calibrations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.calibrations
    ADD CONSTRAINT calibrations_pkey PRIMARY KEY (id);

--
-- Name: production_jobs ex_job_robot_overlap; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_jobs
    ADD CONSTRAINT ex_job_robot_overlap EXCLUDE USING gist (robot_id WITH =, tstzrange(slot_start, slot_end) WITH &&) WHERE ((status = ANY (ARRAY['SCHEDULED'::public.job_status, 'PREPARING'::public.job_status, 'WRITING'::public.job_status, 'PAUSED'::public.job_status])));

--
-- Name: production_jobs ex_job_technician_overlap; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_jobs
    ADD CONSTRAINT ex_job_technician_overlap EXCLUDE USING gist (technician_id WITH =, tstzrange(slot_start, slot_end) WITH &&) WHERE ((status = ANY (ARRAY['SCHEDULED'::public.job_status, 'PREPARING'::public.job_status, 'WRITING'::public.job_status, 'PAUSED'::public.job_status])));

--
-- Name: gripper_calibrations gripper_calibrations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.gripper_calibrations
    ADD CONSTRAINT gripper_calibrations_pkey PRIMARY KEY (id);

--
-- Name: handwriting_style_pages handwriting_style_pages_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.handwriting_style_pages
    ADD CONSTRAINT handwriting_style_pages_pkey PRIMARY KEY (id);

--
-- Name: handwriting_styles handwriting_styles_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.handwriting_styles
    ADD CONSTRAINT handwriting_styles_pkey PRIMARY KEY (id);

--
-- Name: htr_readings htr_readings_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.htr_readings
    ADD CONSTRAINT htr_readings_pkey PRIMARY KEY (id);

--
-- Name: incidents incidents_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.incidents
    ADD CONSTRAINT incidents_pkey PRIMARY KEY (id);

--
-- Name: ink_colors ink_colors_id_pen_type_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ink_colors
    ADD CONSTRAINT ink_colors_id_pen_type_id_key UNIQUE (id, pen_type_id);

--
-- Name: ink_colors ink_colors_pen_type_id_name_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ink_colors
    ADD CONSTRAINT ink_colors_pen_type_id_name_key UNIQUE (pen_type_id, name);

--
-- Name: ink_colors ink_colors_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ink_colors
    ADD CONSTRAINT ink_colors_pkey PRIMARY KEY (id);

--
-- Name: job_events job_events_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.job_events
    ADD CONSTRAINT job_events_pkey PRIMARY KEY (id);

--
-- Name: material_profiles material_profiles_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_profiles
    ADD CONSTRAINT material_profiles_pkey PRIMARY KEY (id);

--
-- Name: messages messages_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.messages
    ADD CONSTRAINT messages_pkey PRIMARY KEY (id);

--
-- Name: notifications notifications_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.notifications
    ADD CONSTRAINT notifications_pkey PRIMARY KEY (id);

--
-- Name: order_inputs order_inputs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.order_inputs
    ADD CONSTRAINT order_inputs_pkey PRIMARY KEY (id);

--
-- Name: orders orders_code_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.orders
    ADD CONSTRAINT orders_code_key UNIQUE (code);

--
-- Name: orders orders_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.orders
    ADD CONSTRAINT orders_pkey PRIMARY KEY (id);

--
-- Name: paper_pen_compats paper_pen_compats_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.paper_pen_compats
    ADD CONSTRAINT paper_pen_compats_pkey PRIMARY KEY (paper_type_id, pen_type_id);

--
-- Name: paper_positions paper_positions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.paper_positions
    ADD CONSTRAINT paper_positions_pkey PRIMARY KEY (id);

--
-- Name: paper_types paper_types_code_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.paper_types
    ADD CONSTRAINT paper_types_code_key UNIQUE (code);

--
-- Name: paper_types paper_types_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.paper_types
    ADD CONSTRAINT paper_types_pkey PRIMARY KEY (id);

--
-- Name: payments payments_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payments
    ADD CONSTRAINT payments_pkey PRIMARY KEY (id);

--
-- Name: pen_types pen_types_code_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pen_types
    ADD CONSTRAINT pen_types_code_key UNIQUE (code);

--
-- Name: pen_types pen_types_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pen_types
    ADD CONSTRAINT pen_types_pkey PRIMARY KEY (id);

--
-- Name: phone_otps phone_otps_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.phone_otps
    ADD CONSTRAINT phone_otps_pkey PRIMARY KEY (id);

--
-- Name: pricing_configs pricing_configs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pricing_configs
    ADD CONSTRAINT pricing_configs_pkey PRIMARY KEY (id);

--
-- Name: pricing_configs pricing_configs_version_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pricing_configs
    ADD CONSTRAINT pricing_configs_version_key UNIQUE (version);

--
-- Name: product_certificates product_certificates_code_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_certificates
    ADD CONSTRAINT product_certificates_code_key UNIQUE (code);

--
-- Name: product_certificates product_certificates_order_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_certificates
    ADD CONSTRAINT product_certificates_order_id_key UNIQUE (order_id);

--
-- Name: product_certificates product_certificates_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_certificates
    ADD CONSTRAINT product_certificates_pkey PRIMARY KEY (id);

--
-- Name: product_photos product_photos_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_photos
    ADD CONSTRAINT product_photos_pkey PRIMARY KEY (id);

--
-- Name: production_jobs production_jobs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_jobs
    ADD CONSTRAINT production_jobs_pkey PRIMARY KEY (id);

--
-- Name: production_snapshots production_snapshots_package_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_snapshots
    ADD CONSTRAINT production_snapshots_package_id_key UNIQUE (package_id);

--
-- Name: production_snapshots production_snapshots_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_snapshots
    ADD CONSTRAINT production_snapshots_pkey PRIMARY KEY (id);

--
-- Name: quality_evaluations quality_evaluations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quality_evaluations
    ADD CONSTRAINT quality_evaluations_pkey PRIMARY KEY (id);

--
-- Name: quotations quotations_order_id_version_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quotations
    ADD CONSTRAINT quotations_order_id_version_key UNIQUE (order_id, version);

--
-- Name: quotations quotations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quotations
    ADD CONSTRAINT quotations_pkey PRIMARY KEY (id);

--
-- Name: review_photos review_photos_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.review_photos
    ADD CONSTRAINT review_photos_pkey PRIMARY KEY (id);

--
-- Name: reviews reviews_order_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.reviews
    ADD CONSTRAINT reviews_order_id_key UNIQUE (order_id);

--
-- Name: reviews reviews_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.reviews
    ADD CONSTRAINT reviews_pkey PRIMARY KEY (id);

--
-- Name: robot_agents robot_agents_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.robot_agents
    ADD CONSTRAINT robot_agents_pkey PRIMARY KEY (id);

--
-- Name: robot_alerts robot_alerts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.robot_alerts
    ADD CONSTRAINT robot_alerts_pkey PRIMARY KEY (id);

--
-- Name: robot_commands robot_commands_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.robot_commands
    ADD CONSTRAINT robot_commands_pkey PRIMARY KEY (id);

--
-- Name: robot_runs robot_runs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.robot_runs
    ADD CONSTRAINT robot_runs_pkey PRIMARY KEY (id);

--
-- Name: robot_runs robot_runs_run_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.robot_runs
    ADD CONSTRAINT robot_runs_run_id_key UNIQUE (run_id);

--
-- Name: robots robots_code_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.robots
    ADD CONSTRAINT robots_code_key UNIQUE (code);

--
-- Name: robots robots_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.robots
    ADD CONSTRAINT robots_pkey PRIMARY KEY (id);

--
-- Name: roles roles_code_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.roles
    ADD CONSTRAINT roles_code_key UNIQUE (code);

--
-- Name: roles roles_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.roles
    ADD CONSTRAINT roles_pkey PRIMARY KEY (id);

--
-- Name: shipments shipments_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.shipments
    ADD CONSTRAINT shipments_pkey PRIMARY KEY (id);

--
-- Name: showcase_posts showcase_posts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.showcase_posts
    ADD CONSTRAINT showcase_posts_pkey PRIMARY KEY (id);

--
-- Name: sketch_approvals sketch_approvals_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sketch_approvals
    ADD CONSTRAINT sketch_approvals_pkey PRIMARY KEY (id);

--
-- Name: sketch_approvals sketch_approvals_quotation_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sketch_approvals
    ADD CONSTRAINT sketch_approvals_quotation_id_key UNIQUE (quotation_id);

--
-- Name: sketch_regions sketch_regions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sketch_regions
    ADD CONSTRAINT sketch_regions_pkey PRIMARY KEY (id);

--
-- Name: sketch_revisions sketch_revisions_order_id_seq_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sketch_revisions
    ADD CONSTRAINT sketch_revisions_order_id_seq_key UNIQUE (order_id, seq);

--
-- Name: sketch_revisions sketch_revisions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sketch_revisions
    ADD CONSTRAINT sketch_revisions_pkey PRIMARY KEY (id);

--
-- Name: sketches sketches_order_id_version_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sketches
    ADD CONSTRAINT sketches_order_id_version_key UNIQUE (order_id, version);

--
-- Name: sketches sketches_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sketches
    ADD CONSTRAINT sketches_pkey PRIMARY KEY (id);

--
-- Name: status_histories status_histories_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.status_histories
    ADD CONSTRAINT status_histories_pkey PRIMARY KEY (id);

--
-- Name: stock_movements stock_movements_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stock_movements
    ADD CONSTRAINT stock_movements_pkey PRIMARY KEY (id);

--
-- Name: stock_receipts stock_receipts_client_ref_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stock_receipts
    ADD CONSTRAINT stock_receipts_client_ref_key UNIQUE (client_ref);

--
-- Name: stock_receipts stock_receipts_code_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stock_receipts
    ADD CONSTRAINT stock_receipts_code_key UNIQUE (code);

--
-- Name: stock_receipts stock_receipts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stock_receipts
    ADD CONSTRAINT stock_receipts_pkey PRIMARY KEY (id);

--
-- Name: stroke_workers stroke_workers_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stroke_workers
    ADD CONSTRAINT stroke_workers_pkey PRIMARY KEY (name);

--
-- Name: studio_drafts studio_drafts_order_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.studio_drafts
    ADD CONSTRAINT studio_drafts_order_id_key UNIQUE (order_id);

--
-- Name: studio_drafts studio_drafts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.studio_drafts
    ADD CONSTRAINT studio_drafts_pkey PRIMARY KEY (id);

--
-- Name: studio_revisions studio_revisions_draft_id_seq_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.studio_revisions
    ADD CONSTRAINT studio_revisions_draft_id_seq_key UNIQUE (draft_id, seq);

--
-- Name: studio_revisions studio_revisions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.studio_revisions
    ADD CONSTRAINT studio_revisions_pkey PRIMARY KEY (id);

--
-- Name: system_settings system_settings_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.system_settings
    ADD CONSTRAINT system_settings_pkey PRIMARY KEY (key);

--
-- Name: technician_robots technician_robots_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.technician_robots
    ADD CONSTRAINT technician_robots_pkey PRIMARY KEY (robot_id);

--
-- Name: templates templates_code_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.templates
    ADD CONSTRAINT templates_code_key UNIQUE (code);

--
-- Name: templates templates_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.templates
    ADD CONSTRAINT templates_pkey PRIMARY KEY (id);

--
-- Name: gripper_calibrations uq_gripper_calibration_version; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.gripper_calibrations
    ADD CONSTRAINT uq_gripper_calibration_version UNIQUE (robot_id, version);

--
-- Name: handwriting_style_pages uq_style_page; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.handwriting_style_pages
    ADD CONSTRAINT uq_style_page UNIQUE (style_id, page_no);

--
-- Name: writing_orders uq_writing_order_source; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.writing_orders
    ADD CONSTRAINT uq_writing_order_source UNIQUE (sketch_id, source_sha256, model_revision);

--
-- Name: ai_chat_consents ux_ai_chat_consents_version; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_chat_consents
    ADD CONSTRAINT ux_ai_chat_consents_version UNIQUE (account_id, policy_version);

--
-- Name: sketch_regions ux_sketch_region; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sketch_regions
    ADD CONSTRAINT ux_sketch_region UNIQUE (sketch_id, page_no, region_no);

--
-- Name: writing_orders writing_orders_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.writing_orders
    ADD CONSTRAINT writing_orders_pkey PRIMARY KEY (id);

--
-- Name: ix_accounts_role; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_accounts_role ON public.accounts USING btree (role_id);

--
-- Name: ix_ai_messages_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ai_messages_created ON public.ai_messages USING btree (created_at);

--
-- Name: ix_ai_messages_session; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ai_messages_session ON public.ai_messages USING btree (session_id, id);

--
-- Name: ix_ai_proposals_order; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ai_proposals_order ON public.ai_proposals USING btree (order_id, status);

--
-- Name: ix_ai_sessions_customer; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ai_sessions_customer ON public.ai_sessions USING btree (customer_id, last_message_at DESC);

--
-- Name: ix_ai_sessions_order; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ai_sessions_order ON public.ai_sessions USING btree (order_id, id) WHERE (order_id IS NOT NULL);

--
-- Name: ix_ai_tool_calls_message; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ai_tool_calls_message ON public.ai_tool_calls USING btree (message_id);

--
-- Name: ix_audit_logs_actor; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_audit_logs_actor ON public.audit_logs USING btree (actor_id, created_at DESC);

--
-- Name: ix_audit_logs_entity; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_audit_logs_entity ON public.audit_logs USING btree (entity_type, entity_id);

--
-- Name: ix_audit_logs_time; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_audit_logs_time ON public.audit_logs USING btree (created_at DESC);

--
-- Name: ix_auth_sessions_account; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_auth_sessions_account ON public.auth_sessions USING btree (account_id) WHERE (revoked_at IS NULL);

--
-- Name: ix_auth_sessions_expiry; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_auth_sessions_expiry ON public.auth_sessions USING btree (expires_at);

--
-- Name: ix_calibrations_job; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_calibrations_job ON public.calibrations USING btree (job_id, created_at DESC);

--
-- Name: ix_htr_readings_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_htr_readings_created ON public.htr_readings USING btree (created_at);

--
-- Name: ix_htr_readings_order; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_htr_readings_order ON public.htr_readings USING btree (order_id, source_key);

--
-- Name: ix_incidents_open; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_incidents_open ON public.incidents USING btree (created_at) WHERE (resolved_at IS NULL);

--
-- Name: ix_incidents_robot; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_incidents_robot ON public.incidents USING btree (robot_id, created_at DESC);

--
-- Name: ix_job_events_job; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_job_events_job ON public.job_events USING btree (job_id, occurred_at);

--
-- Name: ix_jobs_order; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_jobs_order ON public.production_jobs USING btree (order_id);

--
-- Name: ix_jobs_robot; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_jobs_robot ON public.production_jobs USING btree (robot_id, slot_start);

--
-- Name: ix_jobs_technician; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_jobs_technician ON public.production_jobs USING btree (technician_id, slot_start);

--
-- Name: ix_messages_order; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_messages_order ON public.messages USING btree (order_id, created_at);

--
-- Name: ix_messages_unread; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_messages_unread ON public.messages USING btree (order_id) WHERE (read_at IS NULL);

--
-- Name: ix_notifications_account; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_notifications_account ON public.notifications USING btree (account_id, created_at DESC);

--
-- Name: ix_notifications_unread; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_notifications_unread ON public.notifications USING btree (account_id, created_at DESC) WHERE ((channel = 'IN_APP'::public.notification_channel) AND (NOT is_read));

--
-- Name: ix_order_inputs_order; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_order_inputs_order ON public.order_inputs USING btree (order_id, kind, sort_order);

--
-- Name: ix_orders_customer; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_orders_customer ON public.orders USING btree (customer_id, created_at DESC);

--
-- Name: ix_orders_drafts; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_orders_drafts ON public.orders USING btree (customer_id, last_saved_at DESC) WHERE (order_status = 'DRAFT'::public.order_status);

--
-- Name: ix_orders_eta; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_orders_eta ON public.orders USING btree (eta) WHERE (order_status <> ALL (ARRAY['COMPLETED'::public.order_status, 'CANCELLED'::public.order_status, 'REJECTED'::public.order_status]));

--
-- Name: ix_orders_staff; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_orders_staff ON public.orders USING btree (assigned_staff_id) WHERE (assigned_staff_id IS NOT NULL);

--
-- Name: ix_orders_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_orders_status ON public.orders USING btree (order_status, production_status);

--
-- Name: ix_paper_positions_robot; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_paper_positions_robot ON public.paper_positions USING btree (robot_id, created_at DESC);

--
-- Name: ix_payments_order; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_payments_order ON public.payments USING btree (order_id, created_at);

--
-- Name: ix_phone_otps_lookup; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_phone_otps_lookup ON public.phone_otps USING btree (phone, created_at DESC) WHERE (used_at IS NULL);

--
-- Name: ix_product_photos_job; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_product_photos_job ON public.product_photos USING btree (job_id);

--
-- Name: ix_product_photos_order; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_product_photos_order ON public.product_photos USING btree (order_id);

--
-- Name: ix_production_jobs_snapshot; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_production_jobs_snapshot ON public.production_jobs USING btree (snapshot_id) WHERE (snapshot_id IS NOT NULL);

--
-- Name: ix_production_snapshots_order; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_production_snapshots_order ON public.production_snapshots USING btree (order_id, created_at DESC);

--
-- Name: ix_quality_evaluations_job; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_quality_evaluations_job ON public.quality_evaluations USING btree (job_id, created_at DESC);

--
-- Name: ix_quality_evaluations_photo; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_quality_evaluations_photo ON public.quality_evaluations USING btree (photo_id, created_at DESC);

--
-- Name: ix_quotations_expiring; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_quotations_expiring ON public.quotations USING btree (valid_until) WHERE (status = 'SENT'::public.quotation_status);

--
-- Name: ix_quotations_order; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_quotations_order ON public.quotations USING btree (order_id, version DESC);

--
-- Name: ix_quotations_pending_approval; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_quotations_pending_approval ON public.quotations USING btree (created_at) WHERE (adjustment_status = 'PENDING_MANAGER'::public.adjustment_status);

--
-- Name: ix_review_photos_review; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_review_photos_review ON public.review_photos USING btree (review_id, sort_order);

--
-- Name: ix_reviews_public; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_reviews_public ON public.reviews USING btree (created_at DESC, id DESC) WHERE (hidden_at IS NULL);

--
-- Name: ix_robot_agents_session; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_robot_agents_session ON public.robot_agents USING btree (robot_id, expires_at) WHERE ((revoked_at IS NULL) AND ((kind)::text = 'SESSION'::text));

--
-- Name: ix_robot_alerts_job; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_robot_alerts_job ON public.robot_alerts USING btree (job_id, raised_at);

--
-- Name: ix_robot_alerts_open; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_robot_alerts_open ON public.robot_alerts USING btree (robot_id, level DESC, raised_at DESC) WHERE (resolved_at IS NULL);

--
-- Name: ix_robot_commands_job; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_robot_commands_job ON public.robot_commands USING btree (job_id, created_at DESC);

--
-- Name: ix_robot_commands_robot_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_robot_commands_robot_status ON public.robot_commands USING btree (robot_id, status, created_at);

--
-- Name: ix_robot_runs_job; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_robot_runs_job ON public.robot_runs USING btree (job_id, started_at);

--
-- Name: ix_robot_runs_robot; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_robot_runs_robot ON public.robot_runs USING btree (robot_id, started_at DESC);

--
-- Name: ix_shipments_order; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_shipments_order ON public.shipments USING btree (order_id);

--
-- Name: ix_showcase_posts_order; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_showcase_posts_order ON public.showcase_posts USING btree (order_id) WHERE (order_id IS NOT NULL);

--
-- Name: ix_showcase_visible; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_showcase_visible ON public.showcase_posts USING btree (sort_order, created_at DESC) WHERE is_visible;

--
-- Name: ix_sketch_approvals_order; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_sketch_approvals_order ON public.sketch_approvals USING btree (order_id);

--
-- Name: ix_sketch_revisions_order; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_sketch_revisions_order ON public.sketch_revisions USING btree (order_id, seq);

--
-- Name: ix_status_histories_order; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_status_histories_order ON public.status_histories USING btree (order_id, created_at);

--
-- Name: ix_stock_movements_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_stock_movements_created ON public.stock_movements USING btree (created_at DESC);

--
-- Name: ix_stock_movements_item; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_stock_movements_item ON public.stock_movements USING btree (item_kind, item_id, created_at DESC);

--
-- Name: ix_stock_movements_job; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_stock_movements_job ON public.stock_movements USING btree (job_id) WHERE (job_id IS NOT NULL);

--
-- Name: ix_studio_drafts_customer; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_studio_drafts_customer ON public.studio_drafts USING btree (customer_id, status);

--
-- Name: ix_styles_owner; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_styles_owner ON public.handwriting_styles USING btree (owner_id);

--
-- Name: ix_technician_robots_technician; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_technician_robots_technician ON public.technician_robots USING btree (technician_id);

--
-- Name: ix_writing_orders_adopted; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_writing_orders_adopted ON public.writing_orders USING btree (adopted_sketch_id) WHERE (adopted_sketch_id IS NOT NULL);

--
-- Name: ix_writing_orders_applied; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_writing_orders_applied ON public.writing_orders USING btree (applied_sketch_id) WHERE (applied_sketch_id IS NOT NULL);

--
-- Name: ix_writing_orders_queue; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_writing_orders_queue ON public.writing_orders USING btree (status, queued_at);

--
-- Name: uq_gripper_calibration_active; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_gripper_calibration_active ON public.gripper_calibrations USING btree (robot_id) WHERE is_active;

--
-- Name: uq_paper_positions_sheet_in_use; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_paper_positions_sheet_in_use ON public.paper_positions USING btree (robot_id, sheet) WHERE is_active;

--
-- Name: ux_accounts_email; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ux_accounts_email ON public.accounts USING btree (lower((email)::text));

--
-- Name: ux_accounts_verified_phone; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ux_accounts_verified_phone ON public.accounts USING btree (phone) WHERE (phone_verified_at IS NOT NULL);

--
-- Name: ux_ai_messages_client_ref; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ux_ai_messages_client_ref ON public.ai_messages USING btree (session_id, client_ref) WHERE (client_ref IS NOT NULL);

--
-- Name: ux_jobs_one_active_per_order; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ux_jobs_one_active_per_order ON public.production_jobs USING btree (order_id) WHERE (status = ANY (ARRAY['SCHEDULED'::public.job_status, 'PREPARING'::public.job_status, 'WRITING'::public.job_status, 'PAUSED'::public.job_status, 'WRITTEN'::public.job_status]));

--
-- Name: ux_material_profile_combo; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ux_material_profile_combo ON public.material_profiles USING btree (paper_type_id, pen_type_id, ink_color_id, COALESCE(robot_id, (0)::bigint));

--
-- Name: ux_payments_active_refund; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ux_payments_active_refund ON public.payments USING btree (refund_of_id, ((gateway_payload ->> 'refund_kind'::text))) WHERE ((type = 'REFUND'::public.payment_type) AND (status = ANY (ARRAY['PENDING'::public.payment_status, 'SUCCESS'::public.payment_status])));

--
-- Name: ux_payments_gateway_txn; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ux_payments_gateway_txn ON public.payments USING btree (gateway, gateway_txn_id) WHERE (gateway_txn_id IS NOT NULL);

--
-- Name: ux_payments_one_success_per_type; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ux_payments_one_success_per_type ON public.payments USING btree (order_id, type) WHERE ((status = 'SUCCESS'::public.payment_status) AND (type = ANY (ARRAY['DEPOSIT'::public.payment_type, 'FINAL'::public.payment_type, 'SHIPPING'::public.payment_type])));

--
-- Name: ux_pricing_configs_one_active; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ux_pricing_configs_one_active ON public.pricing_configs USING btree (is_active) WHERE is_active;

--
-- Name: ux_production_snapshot_active; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ux_production_snapshot_active ON public.production_snapshots USING btree (order_id) WHERE (revoked_at IS NULL);

--
-- Name: ux_quotations_one_live; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ux_quotations_one_live ON public.quotations USING btree (order_id) WHERE (status = ANY (ARRAY['DRAFT'::public.quotation_status, 'PENDING_APPROVAL'::public.quotation_status, 'SENT'::public.quotation_status]));

--
-- Name: ux_robot_agents_key; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ux_robot_agents_key ON public.robot_agents USING btree (key_hash);

--
-- Name: ux_robot_agents_manager_active; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ux_robot_agents_manager_active ON public.robot_agents USING btree (robot_id) WHERE ((revoked_at IS NULL) AND ((kind)::text = 'MANAGER'::text));

--
-- Name: ux_robot_alerts_one_open; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ux_robot_alerts_one_open ON public.robot_alerts USING btree (robot_id, code, COALESCE(job_id, (0)::bigint)) WHERE (resolved_at IS NULL);

--
-- Name: ux_robot_commands_idem; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ux_robot_commands_idem ON public.robot_commands USING btree (created_by, idempotency_key) WHERE (idempotency_key IS NOT NULL);

--
-- Name: ux_robot_runs_one_open; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ux_robot_runs_one_open ON public.robot_runs USING btree (robot_id) WHERE (ended_at IS NULL);

--
-- Name: ux_shipments_waybill; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ux_shipments_waybill ON public.shipments USING btree (carrier, waybill_code) WHERE (waybill_code IS NOT NULL);

--
-- Name: ux_sketches_one_final; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ux_sketches_one_final ON public.sketches USING btree (order_id) WHERE is_final;

--
-- Name: v_customer_drafts _RETURN; Type: RULE; Schema: public; Owner: -
--

CREATE OR REPLACE VIEW public.v_customer_drafts AS
 SELECT o.id,
    o.code,
    o.customer_id,
    o.order_type,
    o.quantity,
    o.paper_type_id,
    o.pen_type_id,
    o.ink_color_id,
    o.last_saved_at,
    count(i.id) AS input_count
   FROM (public.orders o
     LEFT JOIN public.order_inputs i ON (((i.order_id = o.id) AND (i.deleted_at IS NULL))))
  WHERE (o.order_status = 'DRAFT'::public.order_status)
  GROUP BY o.id;

--
-- Name: accounts trg_accounts_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_accounts_updated_at BEFORE UPDATE ON public.accounts FOR EACH ROW EXECUTE FUNCTION public.fn_set_updated_at();

--
-- Name: alert_catalog trg_alert_catalog_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_alert_catalog_updated_at BEFORE UPDATE ON public.alert_catalog FOR EACH ROW EXECUTE FUNCTION public.fn_set_updated_at();

--
-- Name: handwriting_styles trg_handwriting_styles_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_handwriting_styles_updated_at BEFORE UPDATE ON public.handwriting_styles FOR EACH ROW EXECUTE FUNCTION public.fn_set_updated_at();

--
-- Name: order_inputs trg_order_inputs_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_order_inputs_updated_at BEFORE UPDATE ON public.order_inputs FOR EACH ROW EXECUTE FUNCTION public.fn_set_updated_at();

--
-- Name: orders trg_orders_photo_guard; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_orders_photo_guard BEFORE UPDATE OF production_status ON public.orders FOR EACH ROW EXECUTE FUNCTION public.fn_photo_uploaded_guard();

--
-- Name: orders trg_orders_state_guard; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_orders_state_guard BEFORE INSERT OR UPDATE ON public.orders FOR EACH ROW EXECUTE FUNCTION public.fn_order_state_guard();

--
-- Name: orders trg_orders_status_history; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_orders_status_history AFTER INSERT OR UPDATE ON public.orders FOR EACH ROW EXECUTE FUNCTION public.fn_order_status_history();

--
-- Name: orders trg_orders_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_orders_updated_at BEFORE UPDATE ON public.orders FOR EACH ROW EXECUTE FUNCTION public.fn_set_updated_at();

--
-- Name: paper_positions trg_paper_positions_fill_sheet; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_paper_positions_fill_sheet BEFORE INSERT ON public.paper_positions FOR EACH ROW EXECUTE FUNCTION public.paper_positions_fill_sheet();

--
-- Name: paper_types trg_paper_types_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_paper_types_updated_at BEFORE UPDATE ON public.paper_types FOR EACH ROW EXECUTE FUNCTION public.fn_set_updated_at();

--
-- Name: payments trg_payments_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_payments_updated_at BEFORE UPDATE ON public.payments FOR EACH ROW EXECUTE FUNCTION public.fn_set_updated_at();

--
-- Name: pen_types trg_pen_types_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_pen_types_updated_at BEFORE UPDATE ON public.pen_types FOR EACH ROW EXECUTE FUNCTION public.fn_set_updated_at();

--
-- Name: production_jobs trg_production_jobs_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_production_jobs_updated_at BEFORE UPDATE ON public.production_jobs FOR EACH ROW EXECUTE FUNCTION public.fn_set_updated_at();

--
-- Name: production_snapshots trg_production_snapshot_immutable; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_production_snapshot_immutable BEFORE UPDATE ON public.production_snapshots FOR EACH ROW EXECUTE FUNCTION public.fn_production_snapshot_immutable();

--
-- Name: reviews trg_reviews_guard; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_reviews_guard BEFORE INSERT OR UPDATE OF order_id, customer_id ON public.reviews FOR EACH ROW EXECUTE FUNCTION public.fn_review_guard();

--
-- Name: reviews trg_reviews_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_reviews_updated_at BEFORE UPDATE ON public.reviews FOR EACH ROW EXECUTE FUNCTION public.fn_set_updated_at();

--
-- Name: robots trg_robots_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_robots_updated_at BEFORE UPDATE ON public.robots FOR EACH ROW EXECUTE FUNCTION public.fn_set_updated_at();

--
-- Name: shipments trg_shipments_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_shipments_updated_at BEFORE UPDATE ON public.shipments FOR EACH ROW EXECUTE FUNCTION public.fn_set_updated_at();

--
-- Name: showcase_posts trg_showcase_posts_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_showcase_posts_updated_at BEFORE UPDATE ON public.showcase_posts FOR EACH ROW EXECUTE FUNCTION public.fn_set_updated_at();

--
-- Name: sketch_approvals trg_sketch_approval_immutable; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_sketch_approval_immutable BEFORE UPDATE ON public.sketch_approvals FOR EACH ROW EXECUTE FUNCTION public.fn_sketch_approval_immutable();

--
-- Name: templates trg_templates_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_templates_updated_at BEFORE UPDATE ON public.templates FOR EACH ROW EXECUTE FUNCTION public.fn_set_updated_at();

--
-- Name: accounts accounts_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.accounts
    ADD CONSTRAINT accounts_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.accounts(id);

--
-- Name: accounts accounts_role_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.accounts
    ADD CONSTRAINT accounts_role_id_fkey FOREIGN KEY (role_id) REFERENCES public.roles(id);

--
-- Name: ai_chat_consents ai_chat_consents_account_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_chat_consents
    ADD CONSTRAINT ai_chat_consents_account_id_fkey FOREIGN KEY (account_id) REFERENCES public.accounts(id) ON DELETE CASCADE;

--
-- Name: ai_messages ai_messages_session_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_messages
    ADD CONSTRAINT ai_messages_session_id_fkey FOREIGN KEY (session_id) REFERENCES public.ai_sessions(id) ON DELETE CASCADE;

--
-- Name: ai_proposals ai_proposals_message_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_proposals
    ADD CONSTRAINT ai_proposals_message_id_fkey FOREIGN KEY (message_id) REFERENCES public.ai_messages(id) ON DELETE CASCADE;

--
-- Name: ai_proposals ai_proposals_order_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_proposals
    ADD CONSTRAINT ai_proposals_order_id_fkey FOREIGN KEY (order_id) REFERENCES public.orders(id) ON DELETE CASCADE;

--
-- Name: ai_proposals ai_proposals_parent_proposal_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_proposals
    ADD CONSTRAINT ai_proposals_parent_proposal_id_fkey FOREIGN KEY (parent_proposal_id) REFERENCES public.ai_proposals(id) ON DELETE SET NULL;

--
-- Name: ai_proposals ai_proposals_session_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_proposals
    ADD CONSTRAINT ai_proposals_session_id_fkey FOREIGN KEY (session_id) REFERENCES public.ai_sessions(id) ON DELETE CASCADE;

--
-- Name: ai_proposals ai_proposals_sketch_revision_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_proposals
    ADD CONSTRAINT ai_proposals_sketch_revision_id_fkey FOREIGN KEY (sketch_revision_id) REFERENCES public.sketch_revisions(id) ON DELETE CASCADE;

--
-- Name: ai_sessions ai_sessions_customer_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_sessions
    ADD CONSTRAINT ai_sessions_customer_id_fkey FOREIGN KEY (customer_id) REFERENCES public.accounts(id) ON DELETE CASCADE;

--
-- Name: ai_sessions ai_sessions_draft_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_sessions
    ADD CONSTRAINT ai_sessions_draft_id_fkey FOREIGN KEY (draft_id) REFERENCES public.studio_drafts(id) ON DELETE CASCADE;

--
-- Name: ai_sessions ai_sessions_order_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_sessions
    ADD CONSTRAINT ai_sessions_order_id_fkey FOREIGN KEY (order_id) REFERENCES public.orders(id) ON DELETE CASCADE;

--
-- Name: ai_tool_calls ai_tool_calls_message_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_tool_calls
    ADD CONSTRAINT ai_tool_calls_message_id_fkey FOREIGN KEY (message_id) REFERENCES public.ai_messages(id) ON DELETE CASCADE;

--
-- Name: ai_tool_calls ai_tool_calls_revision_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_tool_calls
    ADD CONSTRAINT ai_tool_calls_revision_id_fkey FOREIGN KEY (revision_id) REFERENCES public.studio_revisions(id) ON DELETE SET NULL;

--
-- Name: ai_tool_calls ai_tool_calls_sketch_revision_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_tool_calls
    ADD CONSTRAINT ai_tool_calls_sketch_revision_id_fkey FOREIGN KEY (sketch_revision_id) REFERENCES public.sketch_revisions(id) ON DELETE SET NULL;

--
-- Name: alert_catalog alert_catalog_updated_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.alert_catalog
    ADD CONSTRAINT alert_catalog_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES public.accounts(id);

--
-- Name: audit_logs audit_logs_actor_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_logs
    ADD CONSTRAINT audit_logs_actor_id_fkey FOREIGN KEY (actor_id) REFERENCES public.accounts(id);

--
-- Name: auth_sessions auth_sessions_account_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.auth_sessions
    ADD CONSTRAINT auth_sessions_account_id_fkey FOREIGN KEY (account_id) REFERENCES public.accounts(id) ON DELETE CASCADE;

--
-- Name: calibrations calibrations_job_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.calibrations
    ADD CONSTRAINT calibrations_job_id_fkey FOREIGN KEY (job_id) REFERENCES public.production_jobs(id) ON DELETE CASCADE;

--
-- Name: calibrations calibrations_paper_type_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.calibrations
    ADD CONSTRAINT calibrations_paper_type_id_fkey FOREIGN KEY (paper_type_id) REFERENCES public.paper_types(id);

--
-- Name: calibrations calibrations_pen_type_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.calibrations
    ADD CONSTRAINT calibrations_pen_type_id_fkey FOREIGN KEY (pen_type_id) REFERENCES public.pen_types(id);

--
-- Name: calibrations calibrations_robot_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.calibrations
    ADD CONSTRAINT calibrations_robot_id_fkey FOREIGN KEY (robot_id) REFERENCES public.robots(id);

--
-- Name: calibrations calibrations_technician_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.calibrations
    ADD CONSTRAINT calibrations_technician_id_fkey FOREIGN KEY (technician_id) REFERENCES public.accounts(id);

--
-- Name: orders fk_orders_current_sketch_revision; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.orders
    ADD CONSTRAINT fk_orders_current_sketch_revision FOREIGN KEY (current_sketch_revision_id) REFERENCES public.sketch_revisions(id) ON DELETE SET NULL;

--
-- Name: orders fk_orders_ink_of_pen; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.orders
    ADD CONSTRAINT fk_orders_ink_of_pen FOREIGN KEY (ink_color_id, pen_type_id) REFERENCES public.ink_colors(id, pen_type_id);

--
-- Name: sketches fk_sketches_source_revision; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sketches
    ADD CONSTRAINT fk_sketches_source_revision FOREIGN KEY (source_revision_id) REFERENCES public.sketch_revisions(id) ON DELETE SET NULL;

--
-- Name: status_histories fk_status_histories_job; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.status_histories
    ADD CONSTRAINT fk_status_histories_job FOREIGN KEY (job_id) REFERENCES public.production_jobs(id) ON DELETE SET NULL;

--
-- Name: studio_drafts fk_studio_drafts_current_revision; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.studio_drafts
    ADD CONSTRAINT fk_studio_drafts_current_revision FOREIGN KEY (current_revision_id) REFERENCES public.studio_revisions(id) ON DELETE SET NULL;

--
-- Name: gripper_calibrations gripper_calibrations_calibrated_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.gripper_calibrations
    ADD CONSTRAINT gripper_calibrations_calibrated_by_fkey FOREIGN KEY (calibrated_by) REFERENCES public.accounts(id);

--
-- Name: gripper_calibrations gripper_calibrations_robot_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.gripper_calibrations
    ADD CONSTRAINT gripper_calibrations_robot_id_fkey FOREIGN KEY (robot_id) REFERENCES public.robots(id);

--
-- Name: handwriting_style_pages handwriting_style_pages_style_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.handwriting_style_pages
    ADD CONSTRAINT handwriting_style_pages_style_id_fkey FOREIGN KEY (style_id) REFERENCES public.handwriting_styles(id) ON DELETE CASCADE;

--
-- Name: handwriting_styles handwriting_styles_approved_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.handwriting_styles
    ADD CONSTRAINT handwriting_styles_approved_by_fkey FOREIGN KEY (approved_by) REFERENCES public.accounts(id);

--
-- Name: handwriting_styles handwriting_styles_owner_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.handwriting_styles
    ADD CONSTRAINT handwriting_styles_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES public.accounts(id);

--
-- Name: handwriting_styles handwriting_styles_source_order_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.handwriting_styles
    ADD CONSTRAINT handwriting_styles_source_order_id_fkey FOREIGN KEY (source_order_id) REFERENCES public.orders(id) ON DELETE SET NULL;

--
-- Name: htr_readings htr_readings_consent_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.htr_readings
    ADD CONSTRAINT htr_readings_consent_by_fkey FOREIGN KEY (consent_by) REFERENCES public.accounts(id) ON DELETE SET NULL;

--
-- Name: htr_readings htr_readings_input_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.htr_readings
    ADD CONSTRAINT htr_readings_input_id_fkey FOREIGN KEY (input_id) REFERENCES public.order_inputs(id) ON DELETE SET NULL;

--
-- Name: htr_readings htr_readings_order_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.htr_readings
    ADD CONSTRAINT htr_readings_order_id_fkey FOREIGN KEY (order_id) REFERENCES public.orders(id) ON DELETE CASCADE;

--
-- Name: incidents incidents_job_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.incidents
    ADD CONSTRAINT incidents_job_id_fkey FOREIGN KEY (job_id) REFERENCES public.production_jobs(id) ON DELETE SET NULL;

--
-- Name: incidents incidents_reported_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.incidents
    ADD CONSTRAINT incidents_reported_by_fkey FOREIGN KEY (reported_by) REFERENCES public.accounts(id);

--
-- Name: incidents incidents_resolved_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.incidents
    ADD CONSTRAINT incidents_resolved_by_fkey FOREIGN KEY (resolved_by) REFERENCES public.accounts(id);

--
-- Name: incidents incidents_robot_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.incidents
    ADD CONSTRAINT incidents_robot_id_fkey FOREIGN KEY (robot_id) REFERENCES public.robots(id);

--
-- Name: ink_colors ink_colors_pen_type_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ink_colors
    ADD CONSTRAINT ink_colors_pen_type_id_fkey FOREIGN KEY (pen_type_id) REFERENCES public.pen_types(id) ON DELETE CASCADE;

--
-- Name: job_events job_events_actor_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.job_events
    ADD CONSTRAINT job_events_actor_id_fkey FOREIGN KEY (actor_id) REFERENCES public.accounts(id);

--
-- Name: job_events job_events_incident_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.job_events
    ADD CONSTRAINT job_events_incident_id_fkey FOREIGN KEY (incident_id) REFERENCES public.incidents(id);

--
-- Name: job_events job_events_job_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.job_events
    ADD CONSTRAINT job_events_job_id_fkey FOREIGN KEY (job_id) REFERENCES public.production_jobs(id) ON DELETE CASCADE;

--
-- Name: material_profiles material_profiles_ink_color_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_profiles
    ADD CONSTRAINT material_profiles_ink_color_id_fkey FOREIGN KEY (ink_color_id) REFERENCES public.ink_colors(id);

--
-- Name: material_profiles material_profiles_measured_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_profiles
    ADD CONSTRAINT material_profiles_measured_by_fkey FOREIGN KEY (measured_by) REFERENCES public.accounts(id);

--
-- Name: material_profiles material_profiles_paper_type_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_profiles
    ADD CONSTRAINT material_profiles_paper_type_id_fkey FOREIGN KEY (paper_type_id) REFERENCES public.paper_types(id);

--
-- Name: material_profiles material_profiles_pen_type_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_profiles
    ADD CONSTRAINT material_profiles_pen_type_id_fkey FOREIGN KEY (pen_type_id) REFERENCES public.pen_types(id);

--
-- Name: material_profiles material_profiles_robot_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_profiles
    ADD CONSTRAINT material_profiles_robot_id_fkey FOREIGN KEY (robot_id) REFERENCES public.robots(id);

--
-- Name: material_profiles material_profiles_verified_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_profiles
    ADD CONSTRAINT material_profiles_verified_by_fkey FOREIGN KEY (verified_by) REFERENCES public.accounts(id);

--
-- Name: messages messages_order_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.messages
    ADD CONSTRAINT messages_order_id_fkey FOREIGN KEY (order_id) REFERENCES public.orders(id) ON DELETE CASCADE;

--
-- Name: messages messages_sender_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.messages
    ADD CONSTRAINT messages_sender_id_fkey FOREIGN KEY (sender_id) REFERENCES public.accounts(id);

--
-- Name: notifications notifications_account_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.notifications
    ADD CONSTRAINT notifications_account_id_fkey FOREIGN KEY (account_id) REFERENCES public.accounts(id) ON DELETE CASCADE;

--
-- Name: notifications notifications_order_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.notifications
    ADD CONSTRAINT notifications_order_id_fkey FOREIGN KEY (order_id) REFERENCES public.orders(id) ON DELETE CASCADE;

--
-- Name: order_inputs order_inputs_handwriting_style_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.order_inputs
    ADD CONSTRAINT order_inputs_handwriting_style_id_fkey FOREIGN KEY (handwriting_style_id) REFERENCES public.handwriting_styles(id);

--
-- Name: order_inputs order_inputs_order_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.order_inputs
    ADD CONSTRAINT order_inputs_order_id_fkey FOREIGN KEY (order_id) REFERENCES public.orders(id) ON DELETE CASCADE;

--
-- Name: order_inputs order_inputs_template_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.order_inputs
    ADD CONSTRAINT order_inputs_template_id_fkey FOREIGN KEY (template_id) REFERENCES public.templates(id);

--
-- Name: orders orders_assigned_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.orders
    ADD CONSTRAINT orders_assigned_by_fkey FOREIGN KEY (assigned_by) REFERENCES public.accounts(id);

--
-- Name: orders orders_assigned_staff_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.orders
    ADD CONSTRAINT orders_assigned_staff_id_fkey FOREIGN KEY (assigned_staff_id) REFERENCES public.accounts(id);

--
-- Name: orders orders_customer_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.orders
    ADD CONSTRAINT orders_customer_id_fkey FOREIGN KEY (customer_id) REFERENCES public.accounts(id);

--
-- Name: orders orders_paper_type_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.orders
    ADD CONSTRAINT orders_paper_type_id_fkey FOREIGN KEY (paper_type_id) REFERENCES public.paper_types(id);

--
-- Name: orders orders_pen_type_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.orders
    ADD CONSTRAINT orders_pen_type_id_fkey FOREIGN KEY (pen_type_id) REFERENCES public.pen_types(id);

--
-- Name: paper_pen_compats paper_pen_compats_paper_type_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.paper_pen_compats
    ADD CONSTRAINT paper_pen_compats_paper_type_id_fkey FOREIGN KEY (paper_type_id) REFERENCES public.paper_types(id) ON DELETE CASCADE;

--
-- Name: paper_pen_compats paper_pen_compats_pen_type_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.paper_pen_compats
    ADD CONSTRAINT paper_pen_compats_pen_type_id_fkey FOREIGN KEY (pen_type_id) REFERENCES public.pen_types(id) ON DELETE CASCADE;

--
-- Name: paper_pen_compats paper_pen_compats_updated_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.paper_pen_compats
    ADD CONSTRAINT paper_pen_compats_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES public.accounts(id);

--
-- Name: paper_positions paper_positions_measured_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.paper_positions
    ADD CONSTRAINT paper_positions_measured_by_fkey FOREIGN KEY (measured_by) REFERENCES public.accounts(id) ON DELETE SET NULL;

--
-- Name: paper_positions paper_positions_paper_type_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.paper_positions
    ADD CONSTRAINT paper_positions_paper_type_id_fkey FOREIGN KEY (paper_type_id) REFERENCES public.paper_types(id) ON DELETE CASCADE;

--
-- Name: paper_positions paper_positions_retired_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.paper_positions
    ADD CONSTRAINT paper_positions_retired_by_fkey FOREIGN KEY (retired_by) REFERENCES public.accounts(id) ON DELETE SET NULL;

--
-- Name: paper_positions paper_positions_robot_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.paper_positions
    ADD CONSTRAINT paper_positions_robot_id_fkey FOREIGN KEY (robot_id) REFERENCES public.robots(id) ON DELETE CASCADE;

--
-- Name: payments payments_confirmed_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payments
    ADD CONSTRAINT payments_confirmed_by_fkey FOREIGN KEY (confirmed_by) REFERENCES public.accounts(id);

--
-- Name: payments payments_order_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payments
    ADD CONSTRAINT payments_order_id_fkey FOREIGN KEY (order_id) REFERENCES public.orders(id);

--
-- Name: payments payments_refund_of_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payments
    ADD CONSTRAINT payments_refund_of_id_fkey FOREIGN KEY (refund_of_id) REFERENCES public.payments(id);

--
-- Name: phone_otps phone_otps_account_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.phone_otps
    ADD CONSTRAINT phone_otps_account_id_fkey FOREIGN KEY (account_id) REFERENCES public.accounts(id) ON DELETE CASCADE;

--
-- Name: pricing_configs pricing_configs_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pricing_configs
    ADD CONSTRAINT pricing_configs_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.accounts(id);

--
-- Name: product_certificates product_certificates_order_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_certificates
    ADD CONSTRAINT product_certificates_order_id_fkey FOREIGN KEY (order_id) REFERENCES public.orders(id) ON DELETE CASCADE;

--
-- Name: product_photos product_photos_job_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_photos
    ADD CONSTRAINT product_photos_job_id_fkey FOREIGN KEY (job_id) REFERENCES public.production_jobs(id);

--
-- Name: product_photos product_photos_order_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_photos
    ADD CONSTRAINT product_photos_order_id_fkey FOREIGN KEY (order_id) REFERENCES public.orders(id) ON DELETE CASCADE;

--
-- Name: product_photos product_photos_uploaded_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_photos
    ADD CONSTRAINT product_photos_uploaded_by_fkey FOREIGN KEY (uploaded_by) REFERENCES public.accounts(id);

--
-- Name: production_jobs production_jobs_order_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_jobs
    ADD CONSTRAINT production_jobs_order_id_fkey FOREIGN KEY (order_id) REFERENCES public.orders(id);

--
-- Name: production_jobs production_jobs_robot_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_jobs
    ADD CONSTRAINT production_jobs_robot_id_fkey FOREIGN KEY (robot_id) REFERENCES public.robots(id);

--
-- Name: production_jobs production_jobs_scheduled_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_jobs
    ADD CONSTRAINT production_jobs_scheduled_by_fkey FOREIGN KEY (scheduled_by) REFERENCES public.accounts(id);

--
-- Name: production_jobs production_jobs_sketch_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_jobs
    ADD CONSTRAINT production_jobs_sketch_id_fkey FOREIGN KEY (sketch_id) REFERENCES public.sketches(id);

--
-- Name: production_jobs production_jobs_snapshot_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_jobs
    ADD CONSTRAINT production_jobs_snapshot_id_fkey FOREIGN KEY (snapshot_id) REFERENCES public.production_snapshots(id);

--
-- Name: production_jobs production_jobs_technician_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_jobs
    ADD CONSTRAINT production_jobs_technician_id_fkey FOREIGN KEY (technician_id) REFERENCES public.accounts(id);

--
-- Name: production_snapshots production_snapshots_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_snapshots
    ADD CONSTRAINT production_snapshots_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.accounts(id);

--
-- Name: production_snapshots production_snapshots_order_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_snapshots
    ADD CONSTRAINT production_snapshots_order_id_fkey FOREIGN KEY (order_id) REFERENCES public.orders(id);

--
-- Name: production_snapshots production_snapshots_payment_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_snapshots
    ADD CONSTRAINT production_snapshots_payment_id_fkey FOREIGN KEY (payment_id) REFERENCES public.payments(id);

--
-- Name: production_snapshots production_snapshots_quotation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_snapshots
    ADD CONSTRAINT production_snapshots_quotation_id_fkey FOREIGN KEY (quotation_id) REFERENCES public.quotations(id);

--
-- Name: production_snapshots production_snapshots_sketch_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_snapshots
    ADD CONSTRAINT production_snapshots_sketch_id_fkey FOREIGN KEY (sketch_id) REFERENCES public.sketches(id);

--
-- Name: quality_evaluations quality_evaluations_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quality_evaluations
    ADD CONSTRAINT quality_evaluations_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.accounts(id);

--
-- Name: quality_evaluations quality_evaluations_job_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quality_evaluations
    ADD CONSTRAINT quality_evaluations_job_id_fkey FOREIGN KEY (job_id) REFERENCES public.production_jobs(id);

--
-- Name: quality_evaluations quality_evaluations_order_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quality_evaluations
    ADD CONSTRAINT quality_evaluations_order_id_fkey FOREIGN KEY (order_id) REFERENCES public.orders(id);

--
-- Name: quality_evaluations quality_evaluations_photo_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quality_evaluations
    ADD CONSTRAINT quality_evaluations_photo_id_fkey FOREIGN KEY (photo_id) REFERENCES public.product_photos(id);

--
-- Name: quality_evaluations quality_evaluations_sketch_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quality_evaluations
    ADD CONSTRAINT quality_evaluations_sketch_id_fkey FOREIGN KEY (sketch_id) REFERENCES public.sketches(id);

--
-- Name: quotations quotations_approved_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quotations
    ADD CONSTRAINT quotations_approved_by_fkey FOREIGN KEY (approved_by) REFERENCES public.accounts(id);

--
-- Name: quotations quotations_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quotations
    ADD CONSTRAINT quotations_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.accounts(id);

--
-- Name: quotations quotations_order_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quotations
    ADD CONSTRAINT quotations_order_id_fkey FOREIGN KEY (order_id) REFERENCES public.orders(id) ON DELETE CASCADE;

--
-- Name: quotations quotations_pricing_config_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quotations
    ADD CONSTRAINT quotations_pricing_config_id_fkey FOREIGN KEY (pricing_config_id) REFERENCES public.pricing_configs(id);

--
-- Name: quotations quotations_sketch_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quotations
    ADD CONSTRAINT quotations_sketch_id_fkey FOREIGN KEY (sketch_id) REFERENCES public.sketches(id);

--
-- Name: review_photos review_photos_review_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.review_photos
    ADD CONSTRAINT review_photos_review_id_fkey FOREIGN KEY (review_id) REFERENCES public.reviews(id) ON DELETE CASCADE;

--
-- Name: reviews reviews_customer_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.reviews
    ADD CONSTRAINT reviews_customer_id_fkey FOREIGN KEY (customer_id) REFERENCES public.accounts(id);

--
-- Name: reviews reviews_order_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.reviews
    ADD CONSTRAINT reviews_order_id_fkey FOREIGN KEY (order_id) REFERENCES public.orders(id) ON DELETE CASCADE;

--
-- Name: robot_agents robot_agents_account_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.robot_agents
    ADD CONSTRAINT robot_agents_account_id_fkey FOREIGN KEY (account_id) REFERENCES public.accounts(id);

--
-- Name: robot_agents robot_agents_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.robot_agents
    ADD CONSTRAINT robot_agents_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.accounts(id);

--
-- Name: robot_agents robot_agents_robot_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.robot_agents
    ADD CONSTRAINT robot_agents_robot_id_fkey FOREIGN KEY (robot_id) REFERENCES public.robots(id);

--
-- Name: robot_alerts robot_alerts_acknowledged_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.robot_alerts
    ADD CONSTRAINT robot_alerts_acknowledged_by_fkey FOREIGN KEY (acknowledged_by) REFERENCES public.accounts(id);

--
-- Name: robot_alerts robot_alerts_code_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.robot_alerts
    ADD CONSTRAINT robot_alerts_code_fkey FOREIGN KEY (code) REFERENCES public.alert_catalog(code);

--
-- Name: robot_alerts robot_alerts_job_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.robot_alerts
    ADD CONSTRAINT robot_alerts_job_id_fkey FOREIGN KEY (job_id) REFERENCES public.production_jobs(id);

--
-- Name: robot_alerts robot_alerts_resolved_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.robot_alerts
    ADD CONSTRAINT robot_alerts_resolved_by_fkey FOREIGN KEY (resolved_by) REFERENCES public.accounts(id);

--
-- Name: robot_alerts robot_alerts_robot_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.robot_alerts
    ADD CONSTRAINT robot_alerts_robot_id_fkey FOREIGN KEY (robot_id) REFERENCES public.robots(id);

--
-- Name: robot_alerts robot_alerts_run_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.robot_alerts
    ADD CONSTRAINT robot_alerts_run_id_fkey FOREIGN KEY (run_id) REFERENCES public.robot_runs(id);

--
-- Name: robot_commands robot_commands_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.robot_commands
    ADD CONSTRAINT robot_commands_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.accounts(id);

--
-- Name: robot_commands robot_commands_job_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.robot_commands
    ADD CONSTRAINT robot_commands_job_id_fkey FOREIGN KEY (job_id) REFERENCES public.production_jobs(id);

--
-- Name: robot_commands robot_commands_robot_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.robot_commands
    ADD CONSTRAINT robot_commands_robot_id_fkey FOREIGN KEY (robot_id) REFERENCES public.robots(id);

--
-- Name: robot_runs robot_runs_authorized_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.robot_runs
    ADD CONSTRAINT robot_runs_authorized_by_fkey FOREIGN KEY (authorized_by) REFERENCES public.accounts(id);

--
-- Name: robot_runs robot_runs_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.robot_runs
    ADD CONSTRAINT robot_runs_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.accounts(id);

--
-- Name: robot_runs robot_runs_job_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.robot_runs
    ADD CONSTRAINT robot_runs_job_id_fkey FOREIGN KEY (job_id) REFERENCES public.production_jobs(id);

--
-- Name: robot_runs robot_runs_robot_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.robot_runs
    ADD CONSTRAINT robot_runs_robot_id_fkey FOREIGN KEY (robot_id) REFERENCES public.robots(id);

--
-- Name: shipments shipments_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.shipments
    ADD CONSTRAINT shipments_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.accounts(id);

--
-- Name: shipments shipments_order_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.shipments
    ADD CONSTRAINT shipments_order_id_fkey FOREIGN KEY (order_id) REFERENCES public.orders(id);

--
-- Name: showcase_posts showcase_posts_order_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.showcase_posts
    ADD CONSTRAINT showcase_posts_order_id_fkey FOREIGN KEY (order_id) REFERENCES public.orders(id) ON DELETE CASCADE;

--
-- Name: showcase_posts showcase_posts_posted_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.showcase_posts
    ADD CONSTRAINT showcase_posts_posted_by_fkey FOREIGN KEY (posted_by) REFERENCES public.accounts(id);

--
-- Name: showcase_posts showcase_posts_source_photo_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.showcase_posts
    ADD CONSTRAINT showcase_posts_source_photo_id_fkey FOREIGN KEY (source_photo_id) REFERENCES public.product_photos(id) ON DELETE SET NULL;

--
-- Name: sketch_approvals sketch_approvals_customer_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sketch_approvals
    ADD CONSTRAINT sketch_approvals_customer_id_fkey FOREIGN KEY (customer_id) REFERENCES public.accounts(id);

--
-- Name: sketch_approvals sketch_approvals_order_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sketch_approvals
    ADD CONSTRAINT sketch_approvals_order_id_fkey FOREIGN KEY (order_id) REFERENCES public.orders(id) ON DELETE CASCADE;

--
-- Name: sketch_approvals sketch_approvals_quotation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sketch_approvals
    ADD CONSTRAINT sketch_approvals_quotation_id_fkey FOREIGN KEY (quotation_id) REFERENCES public.quotations(id) ON DELETE CASCADE;

--
-- Name: sketch_approvals sketch_approvals_sketch_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sketch_approvals
    ADD CONSTRAINT sketch_approvals_sketch_id_fkey FOREIGN KEY (sketch_id) REFERENCES public.sketches(id) ON DELETE CASCADE;

--
-- Name: sketch_regions sketch_regions_edited_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sketch_regions
    ADD CONSTRAINT sketch_regions_edited_by_fkey FOREIGN KEY (edited_by) REFERENCES public.accounts(id);

--
-- Name: sketch_regions sketch_regions_sketch_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sketch_regions
    ADD CONSTRAINT sketch_regions_sketch_id_fkey FOREIGN KEY (sketch_id) REFERENCES public.sketches(id) ON DELETE CASCADE;

--
-- Name: sketch_revisions sketch_revisions_actor_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sketch_revisions
    ADD CONSTRAINT sketch_revisions_actor_id_fkey FOREIGN KEY (actor_id) REFERENCES public.accounts(id) ON DELETE SET NULL;

--
-- Name: sketch_revisions sketch_revisions_order_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sketch_revisions
    ADD CONSTRAINT sketch_revisions_order_id_fkey FOREIGN KEY (order_id) REFERENCES public.orders(id) ON DELETE CASCADE;

--
-- Name: sketch_revisions sketch_revisions_parent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sketch_revisions
    ADD CONSTRAINT sketch_revisions_parent_id_fkey FOREIGN KEY (parent_id) REFERENCES public.sketch_revisions(id) ON DELETE CASCADE;

--
-- Name: sketches sketches_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sketches
    ADD CONSTRAINT sketches_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.accounts(id);

--
-- Name: sketches sketches_order_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sketches
    ADD CONSTRAINT sketches_order_id_fkey FOREIGN KEY (order_id) REFERENCES public.orders(id) ON DELETE CASCADE;

--
-- Name: sketches sketches_render_profile_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sketches
    ADD CONSTRAINT sketches_render_profile_id_fkey FOREIGN KEY (render_profile_id) REFERENCES public.material_profiles(id);

--
-- Name: status_histories status_histories_actor_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.status_histories
    ADD CONSTRAINT status_histories_actor_id_fkey FOREIGN KEY (actor_id) REFERENCES public.accounts(id);

--
-- Name: status_histories status_histories_order_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.status_histories
    ADD CONSTRAINT status_histories_order_id_fkey FOREIGN KEY (order_id) REFERENCES public.orders(id) ON DELETE CASCADE;

--
-- Name: stock_movements stock_movements_actor_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stock_movements
    ADD CONSTRAINT stock_movements_actor_id_fkey FOREIGN KEY (actor_id) REFERENCES public.accounts(id) ON DELETE SET NULL;

--
-- Name: stock_movements stock_movements_job_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stock_movements
    ADD CONSTRAINT stock_movements_job_id_fkey FOREIGN KEY (job_id) REFERENCES public.production_jobs(id) ON DELETE SET NULL;

--
-- Name: stock_movements stock_movements_receipt_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stock_movements
    ADD CONSTRAINT stock_movements_receipt_id_fkey FOREIGN KEY (receipt_id) REFERENCES public.stock_receipts(id) ON DELETE RESTRICT;

--
-- Name: stock_receipts stock_receipts_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stock_receipts
    ADD CONSTRAINT stock_receipts_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.accounts(id) ON DELETE SET NULL;

--
-- Name: studio_drafts studio_drafts_customer_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.studio_drafts
    ADD CONSTRAINT studio_drafts_customer_id_fkey FOREIGN KEY (customer_id) REFERENCES public.accounts(id) ON DELETE CASCADE;

--
-- Name: studio_drafts studio_drafts_order_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.studio_drafts
    ADD CONSTRAINT studio_drafts_order_id_fkey FOREIGN KEY (order_id) REFERENCES public.orders(id) ON DELETE SET NULL;

--
-- Name: studio_revisions studio_revisions_draft_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.studio_revisions
    ADD CONSTRAINT studio_revisions_draft_id_fkey FOREIGN KEY (draft_id) REFERENCES public.studio_drafts(id) ON DELETE CASCADE;

--
-- Name: studio_revisions studio_revisions_parent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.studio_revisions
    ADD CONSTRAINT studio_revisions_parent_id_fkey FOREIGN KEY (parent_id) REFERENCES public.studio_revisions(id) ON DELETE CASCADE;

--
-- Name: system_settings system_settings_updated_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.system_settings
    ADD CONSTRAINT system_settings_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES public.accounts(id);

--
-- Name: technician_robots technician_robots_assigned_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.technician_robots
    ADD CONSTRAINT technician_robots_assigned_by_fkey FOREIGN KEY (assigned_by) REFERENCES public.accounts(id) ON DELETE SET NULL;

--
-- Name: technician_robots technician_robots_robot_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.technician_robots
    ADD CONSTRAINT technician_robots_robot_id_fkey FOREIGN KEY (robot_id) REFERENCES public.robots(id) ON DELETE CASCADE;

--
-- Name: technician_robots technician_robots_technician_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.technician_robots
    ADD CONSTRAINT technician_robots_technician_id_fkey FOREIGN KEY (technician_id) REFERENCES public.accounts(id) ON DELETE CASCADE;

--
-- Name: templates templates_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.templates
    ADD CONSTRAINT templates_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.accounts(id);

--
-- Name: writing_orders writing_orders_adopted_sketch_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.writing_orders
    ADD CONSTRAINT writing_orders_adopted_sketch_id_fkey FOREIGN KEY (adopted_sketch_id) REFERENCES public.sketches(id) ON DELETE SET NULL;

--
-- Name: writing_orders writing_orders_applied_sketch_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.writing_orders
    ADD CONSTRAINT writing_orders_applied_sketch_id_fkey FOREIGN KEY (applied_sketch_id) REFERENCES public.sketches(id) ON DELETE SET NULL;

--
-- Name: writing_orders writing_orders_sketch_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.writing_orders
    ADD CONSTRAINT writing_orders_sketch_id_fkey FOREIGN KEY (sketch_id) REFERENCES public.sketches(id) ON DELETE CASCADE;

--
-- Name: accounts; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.accounts ENABLE ROW LEVEL SECURITY;

--
-- Name: ai_chat_consents; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.ai_chat_consents ENABLE ROW LEVEL SECURITY;

--
-- Name: ai_proposals; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.ai_proposals ENABLE ROW LEVEL SECURITY;

--
-- Name: alembic_version; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.alembic_version ENABLE ROW LEVEL SECURITY;

--
-- Name: alert_catalog; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.alert_catalog ENABLE ROW LEVEL SECURITY;

--
-- Name: audit_logs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.audit_logs ENABLE ROW LEVEL SECURITY;

--
-- Name: auth_sessions; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.auth_sessions ENABLE ROW LEVEL SECURITY;

--
-- Name: calibrations; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.calibrations ENABLE ROW LEVEL SECURITY;

--
-- Name: gripper_calibrations; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.gripper_calibrations ENABLE ROW LEVEL SECURITY;

--
-- Name: handwriting_style_pages; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.handwriting_style_pages ENABLE ROW LEVEL SECURITY;

--
-- Name: handwriting_styles; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.handwriting_styles ENABLE ROW LEVEL SECURITY;

--
-- Name: incidents; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.incidents ENABLE ROW LEVEL SECURITY;

--
-- Name: ink_colors; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.ink_colors ENABLE ROW LEVEL SECURITY;

--
-- Name: job_events; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.job_events ENABLE ROW LEVEL SECURITY;

--
-- Name: messages; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.messages ENABLE ROW LEVEL SECURITY;

--
-- Name: notifications; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.notifications ENABLE ROW LEVEL SECURITY;

--
-- Name: order_inputs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.order_inputs ENABLE ROW LEVEL SECURITY;

--
-- Name: orders; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.orders ENABLE ROW LEVEL SECURITY;

--
-- Name: paper_pen_compats; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.paper_pen_compats ENABLE ROW LEVEL SECURITY;

--
-- Name: paper_positions; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.paper_positions ENABLE ROW LEVEL SECURITY;

--
-- Name: paper_types; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.paper_types ENABLE ROW LEVEL SECURITY;

--
-- Name: payments; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.payments ENABLE ROW LEVEL SECURITY;

--
-- Name: pen_types; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.pen_types ENABLE ROW LEVEL SECURITY;

--
-- Name: phone_otps; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.phone_otps ENABLE ROW LEVEL SECURITY;

--
-- Name: pricing_configs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.pricing_configs ENABLE ROW LEVEL SECURITY;

--
-- Name: product_photos; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.product_photos ENABLE ROW LEVEL SECURITY;

--
-- Name: production_jobs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.production_jobs ENABLE ROW LEVEL SECURITY;

--
-- Name: quality_evaluations; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.quality_evaluations ENABLE ROW LEVEL SECURITY;

--
-- Name: quotations; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.quotations ENABLE ROW LEVEL SECURITY;

--
-- Name: review_photos; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.review_photos ENABLE ROW LEVEL SECURITY;

--
-- Name: reviews; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.reviews ENABLE ROW LEVEL SECURITY;

--
-- Name: robot_agents; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.robot_agents ENABLE ROW LEVEL SECURITY;

--
-- Name: robot_alerts; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.robot_alerts ENABLE ROW LEVEL SECURITY;

--
-- Name: robot_commands; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.robot_commands ENABLE ROW LEVEL SECURITY;

--
-- Name: robot_runs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.robot_runs ENABLE ROW LEVEL SECURITY;

--
-- Name: robots; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.robots ENABLE ROW LEVEL SECURITY;

--
-- Name: roles; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.roles ENABLE ROW LEVEL SECURITY;

--
-- Name: shipments; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.shipments ENABLE ROW LEVEL SECURITY;

--
-- Name: showcase_posts; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.showcase_posts ENABLE ROW LEVEL SECURITY;

--
-- Name: sketches; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.sketches ENABLE ROW LEVEL SECURITY;

--
-- Name: status_histories; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.status_histories ENABLE ROW LEVEL SECURITY;

--
-- Name: stock_movements; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.stock_movements ENABLE ROW LEVEL SECURITY;

--
-- Name: stock_receipts; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.stock_receipts ENABLE ROW LEVEL SECURITY;

--
-- Name: stroke_workers; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.stroke_workers ENABLE ROW LEVEL SECURITY;

--
-- Name: system_settings; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.system_settings ENABLE ROW LEVEL SECURITY;

--
-- Name: technician_robots; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.technician_robots ENABLE ROW LEVEL SECURITY;

--
-- Name: templates; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.templates ENABLE ROW LEVEL SECURITY;

--
-- Name: writing_orders; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.writing_orders ENABLE ROW LEVEL SECURITY;

--
-- PostgreSQL database dump complete
--


-- pg_dump empties the search_path; the data below uses plain table names.
SET search_path TO public;

-- =====================================================================================================================
-- 2. Migration marker
-- =====================================================================================================================
INSERT INTO alembic_version (version_num) VALUES ('0048');

-- =====================================================================================================================
-- 3. Reference data (roles, demo accounts, first price list, pen types) - from the baseline script, section 9
-- =====================================================================================================================
BEGIN;
-- ---------------------------------------------------------------------
-- 9. SEED
-- ---------------------------------------------------------------------
-- 5 vai trò (FR-03)
INSERT INTO roles (id, code, name, description) VALUES
  (1, 'CUSTOMER',        'Customer',        'Khách hàng: đặt đơn, duyệt báo giá, thanh toán, nghiệm thu'),
  (2, 'STAFF',           'Staff',           'Nhân viên xưởng: tiếp nhận đơn, phác thảo, báo giá, giao hàng'),
  (3, 'TECHNICAL_STAFF', 'Technical Staff', 'Kỹ thuật viên: vận hành robot FR3 qua Flutter App'),
  (4, 'MANAGER',         'Manager',         'Quản lý xưởng: robot, vật liệu, giá, lập lịch'),
  (5, 'ADMIN',           'Admin',           'Quản trị hệ thống: tài khoản, tích hợp, tham số, audit log');

-- 1 tài khoản mẫu cho mỗi vai trò. Mật khẩu chung: ChangeMe@123 (bcrypt) - ĐỔI NGAY khi triển khai.
INSERT INTO accounts (role_id, email, password_hash, full_name, phone, phone_verified_at) VALUES
  (5, 'admin@netviet.vn',     crypt('ChangeMe@123', gen_salt('bf', 10)), 'System Admin',       NULL, NULL),
  (4, 'manager@netviet.vn',   crypt('ChangeMe@123', gen_salt('bf', 10)), 'Workshop Manager',   NULL, NULL),
  (2, 'staff@netviet.vn',     crypt('ChangeMe@123', gen_salt('bf', 10)), 'Order Staff',        NULL, NULL),
  (3, 'tech@netviet.vn',      crypt('ChangeMe@123', gen_salt('bf', 10)), 'Technical Staff',    NULL, NULL),
  (1, 'customer@example.com', crypt('ChangeMe@123', gen_salt('bf', 10)), 'Demo Customer', '0900000000', now());
UPDATE accounts SET created_by = (SELECT id FROM accounts WHERE email = 'admin@netviet.vn')
 WHERE role_id IN (2, 3, 4);

-- Bảng giá phiên bản 1: K_cx, d(Q), p_min, ±15% theo report; u, W_min, S lấy từ ví dụ minh hoạ
-- trong FR-29 (300 VND/ký tự, 50.000, 100.000) - Manager chỉnh lại giá thật.
INSERT INTO pricing_configs (version, is_active, u_ot1, u_ot2, u_ot3, w_min, s_ot1, s_ot2, s_ot3, note, created_by)
SELECT 1, TRUE, 300, 300, 300, 50000, 100000, 100000, 100000,
       'Giá khởi tạo theo ví dụ minh hoạ FR-29', id
FROM accounts WHERE email = 'manager@netviet.vn';

-- Loại bút theo bảng lực mục 3.6.2 (giá trị khởi điểm, chốt sau thí nghiệm)
INSERT INTO pen_types (code, name, category, stroke_width_mm, f_target_n, f_min_n, f_max_n, f_hard_n, v_max_mm_s) VALUES
  ('BALL07',  'Ballpoint 0.7 mm', 'BALLPOINT', 0.70, 1.00, 0.60, 1.40, 4.00, 40),
  ('GEL05',   'Gel pen 0.5 mm',   'GEL',       0.50, 0.60, 0.36, 0.84, 3.00, 30),
  ('FINE03',  'Fineliner 0.3 mm', 'FINELINER', 0.30, 0.40, 0.24, 0.56, 2.00, 25),
  ('FOUNT',   'Fountain pen',     'FOUNTAIN',  0.60, 0.30, 0.18, 0.42, 2.00, 20),
  ('BRUSH',   'Brush pen',        'BRUSH',     2.00, 0.80, 0.48, 1.12, 3.50, 15);
-- [GIẢ ĐỊNH] độ rộng nét bút máy 0.6 mm và bút lông 2.0 mm (report không ghi).

-- Catalogue codes in the system's format (migration 0043)
UPDATE paper_types SET code = 'PAP-A4-001' WHERE code = 'PLAIN80_A4';
UPDATE paper_types SET code = 'PAP-A4-002' WHERE code = 'ART120_A4';
UPDATE paper_types SET code = 'PAP-A4-003' WHERE code = 'COATED150_A4';
UPDATE paper_types SET code = 'PAP-A4-004' WHERE code = 'MAU_CAM_A4';
UPDATE paper_types SET code = 'PAP-A4-005' WHERE code = 'MAU_DO_A4';
UPDATE paper_types SET code = 'PAP-A4-006' WHERE code = 'MAU_HONGPHAN_A4';
UPDATE paper_types SET code = 'PAP-A4-007' WHERE code = 'MAU_TIM_A4';
UPDATE paper_types SET code = 'PAP-A4-008' WHERE code = 'MAU_VANGNHAT_A4';
UPDATE paper_types SET code = 'PAP-A4-009' WHERE code = 'MAU_XAM_A4';
UPDATE paper_types SET code = 'PAP-A4-010' WHERE code = 'MAU_XANHDUONG_A4';
UPDATE paper_types SET code = 'PAP-A4-011' WHERE code = 'MAU_XANHNGOC_A4';
UPDATE paper_types SET code = 'PAP-A5-001' WHERE code = 'PLAIN80_A5';
UPDATE paper_types SET code = 'PAP-A5-002' WHERE code = 'ART120_A5';
UPDATE paper_types SET code = 'PAP-A5-003' WHERE code = 'CARD250_A5';
UPDATE paper_types SET code = 'PAP-A5-004' WHERE code = 'PHIENVAICAC_A5';
UPDATE paper_types SET code = 'PAP-A5-005' WHERE code = 'THU_LAVENDER_A5';
UPDATE paper_types SET code = 'PAP-A5-006' WHERE code = 'THU_HOAHONG_A5';
UPDATE paper_types SET code = 'PAP-A5-007' WHERE code = 'KRAFT_VINTAGE1_A5';
UPDATE paper_types SET code = 'PAP-A5-008' WHERE code = 'KRAFT_VINTAGE2_A5';
UPDATE paper_types SET code = 'PAP-A5-009' WHERE code = 'KRAFT_VINTAGE3_A5';
UPDATE paper_types SET code = 'PAP-A5-010' WHERE code = 'VINTAGE_CO1_A5';
UPDATE paper_types SET code = 'PAP-A5-011' WHERE code = 'VINTAGE_CO2_A5';
UPDATE paper_types SET code = 'PAP-A6-001' WHERE code = 'CARD250_A6';
UPDATE paper_types SET code = 'PAP-A6-002' WHERE code = 'THIEP_CMSN1_A6';
UPDATE pen_types SET code = 'PEN-BAL-001' WHERE code = 'BALL07';
UPDATE pen_types SET code = 'PEN-GEL-001' WHERE code = 'GEL05';
UPDATE pen_types SET code = 'PEN-FIN-001' WHERE code = 'FINE03';
UPDATE pen_types SET code = 'PEN-FTN-001' WHERE code = 'FOUNT';
UPDATE pen_types SET code = 'PEN-BRS-001' WHERE code = 'BRUSH';
UPDATE templates SET code = 'TPL-001' WHERE code = 'HERSHEY_SIMPLEX';
UPDATE templates SET code = 'TPL-002' WHERE code = 'HERSHEY_ROMAN';
UPDATE templates SET code = 'TPL-003' WHERE code = 'HERSHEY_SCRIPT';
UPDATE templates SET code = 'TPL-004' WHERE code = 'HERSHEY_CURSIVE';
UPDATE templates SET code = 'TPL-005' WHERE code = 'PLAYPEN_SANS';
UPDATE templates SET code = 'TPL-006' WHERE code = 'PANGOLIN';
UPDATE templates SET code = 'TPL-007' WHERE code = 'PATRICK_HAND';
UPDATE templates SET code = 'TPL-008' WHERE code = 'MALI_LIGHT';
UPDATE templates SET code = 'TPL-009' WHERE code = 'ITIM';
UPDATE templates SET code = 'TPL-010' WHERE code = 'MERIENDA';
UPDATE templates SET code = 'TPL-011' WHERE code = 'GREAT_VIBES';
UPDATE templates SET code = 'TPL-012' WHERE code = 'DANCING_SCRIPT';
UPDATE templates SET code = 'TPL-013' WHERE code = 'MS_MADI';
UPDATE templates SET code = 'TPL-014' WHERE code = 'PACIFICO';
UPDATE templates SET code = 'TPL-015' WHERE code = 'ALLURA';
UPDATE robots SET code = 'ROB-01' WHERE code = 'FR3-01';

-- Default system settings (migration 0002)
INSERT INTO system_settings (key, value, description) VALUES
  ('quotation_valid_days',        '7'::jsonb,   'BR-08: hiệu lực báo giá (ngày)'),
  ('auto_accept_days',            '7'::jsonb,   'FR-28: tự nghiệm thu sau (ngày)'),
  ('accept_reminder_days',        '3'::jsonb,   'Nhắc nghiệm thu sau (ngày)'),
  ('eta_cancel_threshold_days',   '7'::jsonb,   'BR-16: dời ETA lũy kế vượt ngưỡng thì được huỷ hoàn 100%'),
  ('price_adjust_threshold_pct',  '15'::jsonb,  'BR-09: ngưỡng điều chỉnh giá của Staff'),
  ('image_retention_days',        '90'::jsonb,  'BR-23: xoá ảnh sau (ngày)'),
  ('max_upload_mb',               '20'::jsonb,  'BR-04'),
  ('max_pages_per_order',         '10'::jsonb,  'BR-04'),
  ('max_paper_size',              '"A4"'::jsonb,'BR-07'),
  ('fallback_shipping_fees',      '{"FLAT_BOX_A5": 25000, "FLAT_BOX_A4": 30000, "TUBE": 45000}'::jsonb,
                                  'FR-21: phí dự phòng khi API hãng lỗi (giá trị khởi tạo, Admin chỉnh)'),
  ('integrations_enabled',        '{"VNPAY": false, "MOMO": false, "GHN": false, "GHTK": false, "SMTP": false, "SMS": false}'::jsonb,
                                  'UC-49: bật/tắt tích hợp. Khoá API nằm ở secret store/env, không lưu DB.')
ON CONFLICT (key) DO NOTHING;

-- Robot alert catalogue (migration 0008): level 4 = press the physical E-Stop now
INSERT INTO alert_catalog (code, level, title_vi, action_vi, estop_advised, notify_roles, send_email) VALUES
  ('STOP_NOT_EFFECTIVE', 4, 'Đã gửi lệnh dừng nhưng đầu bút vẫn đang di chuyển.', 'BẤM NÚT E-STOP NGAY. Phần mềm không thể tự dừng robot trong trường hợp này.', true, ARRAY['TECHNICAL_STAFF', 'MANAGER']::text[], true),
  ('LINK_LOST_MOVING', 4, 'Mất kết nối với robot khi robot đang chạy.', 'Nếu robot còn chuyển động, BẤM NÚT E-STOP NGAY. Sau đó kiểm tra dây mạng và nguồn.', true, ARRAY['TECHNICAL_STAFF', 'MANAGER']::text[], true),
  ('TRACKING_ERROR', 4, 'Đầu bút lệch xa đường đã định.', 'BẤM NÚT E-STOP NGAY. Không chạy lại cho tới khi xác định nguyên nhân.', true, ARRAY['TECHNICAL_STAFF', 'MANAGER']::text[], true),
  ('CONTROLLER_SAFETY_FAULT', 4, 'Robot báo lỗi an toàn hoặc va chạm trong lúc di chuyển.', 'BẤM NÚT E-STOP NGAY nếu robot chưa đứng yên, rồi gọi Manager.', true, ARRAY['TECHNICAL_STAFF', 'MANAGER']::text[], true),
  ('OVER_FORCE_STILL', 4, 'Lực ép vẫn vượt giới hạn dù đã gửi lệnh dừng.', 'BẤM NÚT E-STOP NGAY. Bút hoặc giấy có thể đang bị kẹt.', true, ARRAY['TECHNICAL_STAFF', 'MANAGER']::text[], true),
  ('OVER_FORCE', 3, 'Bút ép quá mạnh, robot đã tự dừng và nhấc bút.', 'Kiểm tra bút và tờ giấy (cong, kẹt, sai độ cao). Sau đó chọn tiếp tục hoặc bỏ qua nét dở; không tự chạy lại từ đầu.', false, ARRAY['TECHNICAL_STAFF', 'MANAGER']::text[], false),
  ('SENSOR_LOST', 3, 'Mất tín hiệu cảm biến lực, robot đã dừng.', 'Kiểm tra dây USB của gripper rồi chạy lại bước kiểm tra trước khi viết.', false, ARRAY['TECHNICAL_STAFF', 'MANAGER']::text[], false),
  ('STROKE_LOST', 3, 'Bút rời khỏi giấy khi đang viết, robot đã tạm dừng.', 'Kiểm tra giấy có bị nhấc lên hoặc bút có hết mực không, rồi tiếp tục hoặc bỏ qua nét dở.', false, ARRAY['TECHNICAL_STAFF']::text[], false),
  ('RUN_OUTCOME_UNKNOWN', 3, 'Mất kết nối giữa chừng: chưa biết bản viết đã đến đâu.', 'Nhìn tờ giấy, xác định nét nào đã viết xong, rồi chọn nét bắt đầu lại. Không tự chạy lại từ đầu.', false, ARRAY['TECHNICAL_STAFF', 'MANAGER']::text[], false),
  ('STROKE_INTERRUPTED', 3, 'Một nét đang viết dở khi dừng.', 'Xem nét dở trên giấy rồi chọn viết lại nét đó hoặc bỏ qua.', false, ARRAY['TECHNICAL_STAFF']::text[], false),
  ('PREFLIGHT_REFUSED', 2, 'Chưa chạy được vì bước kiểm tra trước khi chạy không đạt.', 'Đọc lý do hiển thị và xử lý (hiệu chuẩn, gripper, vị trí bút). Robot không di chuyển.', false, ARRAY['TECHNICAL_STAFF']::text[], false),
  ('CALIBRATION_OLD', 2, 'Hiệu chuẩn đã cũ.', 'Nên hiệu chuẩn lại mặt giấy trước khi viết tiếp.', false, ARRAY['TECHNICAL_STAFF']::text[], false),
  ('FORCE_NEAR_LIMIT', 2, 'Lực ép thường xuyên sát giới hạn.', 'Kiểm tra bút, giấy và độ cao đặt bút.', false, ARRAY['TECHNICAL_STAFF']::text[], false),
  ('DROPPED_FRAMES', 2, 'Cảm biến lực mất nhiều gói tin.', 'Kiểm tra dây USB của gripper.', false, ARRAY['TECHNICAL_STAFF']::text[], false),
  ('AGENT_OFFLINE', 2, 'Máy trạm điều khiển không báo về máy chủ.', 'Kiểm tra máy trạm và mạng. Nếu robot đang chạy, đứng cạnh nút E-Stop.', false, ARRAY['MANAGER']::text[], false),
  ('PAPER_CHANGE', 1, 'Cần đặt tờ giấy mới cho trang kế tiếp.', 'Đặt giấy mới, kẹp chặt rồi xác nhận để tiếp tục.', false, ARRAY['TECHNICAL_STAFF']::text[], false),
  ('BACKEND_LINK_LOST', 3, 'Máy trạm mất kết nối tới hệ thống trong lúc đang viết: robot đã viết xong nét hiện tại, nhấc bút và tạm dừng.', 'Kiểm tra mạng của máy trạm. Khi kết nối lại, chọn tiếp tục hoặc dừng job. Nếu thấy robot chuyển động bất thường, dùng nút dừng khẩn vật lý.', false, ARRAY['TECHNICAL_STAFF', 'MANAGER']::text[], false)
ON CONFLICT (code) DO NOTHING;
COMMIT;

-- =====================================================================================================================
-- 4. Supabase only: the REST roles must not reach the tables (the API talks to Postgres directly). Skipped elsewhere.
-- =====================================================================================================================
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
    REVOKE ALL ON ALL TABLES    IN SCHEMA public FROM anon, authenticated;
    REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM anon, authenticated;
    REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM anon, authenticated;
    ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES    FROM anon, authenticated;
    ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM anon, authenticated;
    ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON FUNCTIONS FROM anon, authenticated;
  END IF;
END $$;
