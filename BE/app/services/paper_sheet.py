"""Owner 2026-12-06: the sheet of a paper type (`PaperType.sheet`: class, orientation, measured size) cannot change while
open orders are written on it.

Their sketch, their quotation and the trajectory the robot gets are laid out for the sheet of that time (each page names
it, trajectory.Page.paper_size), while the job reads the paper's sheet from the catalogue when it calibrates: after the
change the technician would be asked to calibrate the new sheet and the agent would stop with SHEET_SIZE_MISMATCH, after
the corners were measured. A paper of another size is another paper: the Manager retires this one and adds a new one.
Name, price, stock, margins and ruling still change.

Used by the Manager's paper update (manager_catalog.update_paper) and the technician's writing-area form
(paper_positions.set_writing_area). The job checks the other way round (technician._sheet_mismatch), for what slipped
past this: a change made before the rule, a change by SQL.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.catalog import PaperType
from app.models.order import Order, OrderStatus
from app.models.sketch import Sketch

# From the Staff's sketch (ACCEPTED) to the delivery. Draft / submitted orders are left out: the Staff makes their sketch
# again when taking the order, and the quotation refuses a sketch of another sheet before any money (quotations.py).
SHEET_IN_USE_STATUSES = (OrderStatus.ACCEPTED, OrderStatus.AWAITING_PRIVACY, OrderStatus.QUOTED, OrderStatus.AWAITING_DEPOSIT,
                         OrderStatus.CONFIRMED, OrderStatus.AWAITING_ACCEPTANCE, OrderStatus.AWAITING_FINAL_PAYMENT,
                         OrderStatus.READY_TO_DELIVER, OrderStatus.DELIVERING)


def orders_on_sheet(session: Session, paper_id: int) -> list[str]:
    """Codes of the open orders whose sketch was laid out on this paper, oldest first."""
    stmt = (select(Order.code)
            .where(Order.paper_type_id == paper_id, Order.order_status.in_(SHEET_IN_USE_STATUSES),
                   select(Sketch.id).where(Sketch.order_id == Order.id).exists())
            .order_by(Order.id))
    return list(session.scalars(stmt))


def require_sheet_free(session: Session, paper: PaperType, before: str, after: str) -> None:
    """Refuse (409 PAPER_SHEET_IN_USE, naming the orders) a change of the paper's sheet from `before` to `after` while open
    orders are written on it. Nothing happens when the sheet stays."""
    if before == after:
        return
    codes = orders_on_sheet(session, paper.id)
    if not codes:
        return
    shown = ", ".join(codes[:5]) + (f" và {len(codes) - 5} đơn khác" if len(codes) > 5 else "")
    raise AppError(409, "PAPER_SHEET_IN_USE",
                   f"Không đổi được khổ, chiều hay số đo của giấy {paper.name}: {len(codes)} đơn chưa xong đã dàn phác thảo "
                   f"theo tờ {before} ({shown}). Hãy tắt giấy này và thêm loại giấy mới với số đo mới; tên, giá, tồn kho, "
                   "lề và dòng kẻ vẫn sửa được.",
                   {"orders": codes, "sheet": before, "new_sheet": after})
