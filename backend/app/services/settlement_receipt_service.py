"""Read-only settlement proof. Financial rows are read in one database snapshot."""
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import aliased
from pydantic import ValidationError

from app.core.exceptions import BusinessValidationError, NotFoundError
from app.models.debt import Debt, DebtStatus
from app.models.debt_repayment import DebtRepayment
from app.models.device_event import DeviceEvent, DeviceEventType
from app.models.order import Order, OrderPaymentStatus, OrderStatus
from app.models.payos_payment import PayosPayment, PayosPaymentStatus
from app.models.session_finalization import SessionFinalization
from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus
from app.models.wallet import Wallet
from app.models.wallet_transaction import WalletTransaction, WalletTransactionDirection, WalletTransactionStatus, WalletTransactionType
from app.schemas.session_finalization import SessionFinalRequest
from app.services.debt_service import whole_vnd
from app.services.session_cart_service import SessionCartService


@dataclass
class SettlementProjection:
    session: ShoppingSession
    final: SessionFinalization | None
    order: Order | None
    wallet: Wallet | None
    debt: Debt | None
    fields: dict = field(default_factory=lambda: dict(total=None, charged=None, debt_original=None,
        debt_remaining=None, debt_id=None, settlement_state=None, wallet_balance_after=None,
        payment_method=None, external_paid=None))
    settled: bool = False
    review: bool = False


class SettlementReceiptService:
    def __init__(self, db):
        self.db = db

    def get(self, session_id):
        purchase, refund, movement, funding = [aliased(WalletTransaction) for _ in range(4)]
        allocated = select(func.sum(DebtRepayment.amount)).where(
            DebtRepayment.wallet_transaction_id == movement.id).correlate(movement).scalar_subquery()
        captures = select(func.count(WalletTransaction.id)).where(
            WalletTransaction.session_id == ShoppingSession.id,
            WalletTransaction.transaction_type.in_((WalletTransactionType.PURCHASE, WalletTransactionType.DEBIT)),
        ).correlate(ShoppingSession).scalar_subquery()
        debts = select(func.count(Debt.id)).where(
            Debt.session_id == ShoppingSession.id).correlate(ShoppingSession).scalar_subquery()
        rows = self.db.execute(select(ShoppingSession, SessionFinalization, Order, Wallet, Debt,
            purchase, refund, DebtRepayment, movement, funding, allocated, captures, debts, PayosPayment)
            .select_from(ShoppingSession)
            .outerjoin(SessionFinalization, SessionFinalization.session_id == ShoppingSession.id)
            .outerjoin(Order, Order.session_id == ShoppingSession.id)
            .outerjoin(Wallet, Wallet.user_id == ShoppingSession.user_id)
            .outerjoin(Debt, Debt.order_id == Order.id)
            .outerjoin(purchase, (purchase.order_id == Order.id) & purchase.transaction_type.in_(
                (WalletTransactionType.PURCHASE, WalletTransactionType.DEBIT)))
            .outerjoin(refund, (refund.order_id == Order.id) & (refund.transaction_type == WalletTransactionType.REFUND))
            .outerjoin(DebtRepayment, DebtRepayment.debt_id == Debt.id)
            .outerjoin(movement, movement.id == DebtRepayment.wallet_transaction_id)
            .outerjoin(funding, funding.id == movement.reference_id)
            .outerjoin(PayosPayment, (PayosPayment.order_id == Order.id) & PayosPayment.fulfilled.is_(True))
            .where(ShoppingSession.id == session_id).execution_options(populate_existing=True)).all()
        if not rows:
            raise NotFoundError("Shopping session not found.")
        view = SettlementProjection(*rows[0][:5])
        try:
            self._prove(view, rows)
        except (BusinessValidationError, ValidationError, ValueError, TypeError):
            view.review = True
        if view.review:
            view.settled = False
            view.fields["settlement_state"] = "REVIEW_REQUIRED"
        return view

    @staticmethod
    def _require(condition):
        if not condition:
            raise BusinessValidationError("Settlement evidence is inconsistent.")

    def _prove(self, view, rows):
        session, final, order, wallet, debt = view.session, view.final, view.order, view.wallet, view.debt
        require = self._require
        if final and final.status in {"REVIEW_REQUIRED", "AWAITING_EVENTS", "RETRYABLE_FAILURE"}:
            # A normal sequence wait/retry is still processing, not a new
            # review decision. Financial evidence in such a phase is unsafe.
            view.review = (final.status == "REVIEW_REQUIRED" or order is not None
                           or (final.response_json or {}).get("ack_state") == "COMPLETED")
            return
        if order is None:
            if final and final.status == "COMPLETED":
                require(rows[0][11] == rows[0][12] == 0)
                self._physical(view)
                require(session.status == ShoppingSessionStatus.COMPLETED)
                saved = final.response_json or {}
                after = saved.get("wallet_balance_after")
                if after is None:
                    from decimal import Decimal
                    after = whole_vnd(Decimal(saved["wallet_balance"])) if saved.get("wallet_balance") is not None else whole_vnd(wallet.balance) if wallet else None
                view.fields.update(total=0, charged=0, debt_original=0, debt_remaining=0,
                                   settlement_state="FULLY_PAID", wallet_balance_after=after)
                view.settled = True
            return
        total = whole_vnd(order.final_amount)
        view.fields["total"] = total
        purchases = {row[5].id: row[5] for row in rows if row[5] is not None}
        require(len(purchases) <= 1 and rows[0][11] == len(purchases)
                and rows[0][12] == int(debt is not None))
        initial = next(iter(purchases.values()), None)
        external = {row[13].id: row[13] for row in rows if row[13] is not None}
        if external:
            require(len(external) == 1 and not purchases and debt is None
                    and not any(row[6] is not None for row in rows))
            paid = next(iter(external.values()))
            require(paid.status == PayosPaymentStatus.PAID and paid.amount == paid.paid_amount == total
                    and total > 0 and paid.currency == order.currency == "VND" and paid.paid_at is not None
                    and not paid.failure_reason and order.payment_status == OrderPaymentStatus.PAID
                    and order.status == OrderStatus.COMPLETED and order.user_id == session.user_id
                    and session.status == ShoppingSessionStatus.COMPLETED)
            if final:
                require(final.status in {"COMPLETED", "PAYMENT_REQUIRED", "PAYMENT_FAILED"})
                self._physical(view)
                saved = final.response_json or {}
                for key, expected in dict(total=total, charged=0, debt_original=0,
                        debt_remaining=0, debt_id=None, payment_method="payos", external_paid=paid.amount).items():
                    require(saved.get(key) is None or (type(saved[key]) is type(expected) and saved[key] == expected))
            view.fields.update(total=total, charged=0, debt_original=0, debt_remaining=0,
                               payment_method="payos", external_paid=paid.amount, settlement_state="FULLY_PAID")
            view.settled = True
            return
        if debt is None and not initial and order.payment_status in {OrderPaymentStatus.UNPAID, OrderPaymentStatus.FAILED}:
            return
        require(order.user_id == session.user_id and wallet is not None and wallet.currency == order.currency == "VND")
        require(order.wallet_id in {None, wallet.id})
        charged = whole_vnd(initial.amount) if initial else 0
        if initial:
            require(self._movement(initial, wallet, WalletTransactionDirection.DEBIT)
                    and initial.session_id == session.id and charged > 0
                    and whole_vnd(initial.balance_before) - whole_vnd(initial.balance_after) == charged)
        if debt is None:
            # A payable order without durable payment is progress, not success.
            if order.payment_status not in {OrderPaymentStatus.PAID, OrderPaymentStatus.REFUNDED}:
                require(not initial)
                return
            require(initial is not None and charged == total and session.status == ShoppingSessionStatus.COMPLETED)
            after = whole_vnd(initial.balance_after)
            original = remaining = 0
        else:
            original, remaining = debt.original_amount, debt.remaining_amount
            require(debt.user_id == order.user_id and debt.session_id == session.id and debt.currency == "VND"
                    and original > 0 and 0 <= remaining <= original and charged + original == total)
            after = whole_vnd(initial.balance_after) if initial else 0
            require(after == 0)
            repayments = {row[7].id: row for row in rows if row[7] is not None}
            for row in repayments.values():
                allocation, debit, credit, aggregate = row[7:11]
                require(debit is not None and credit is not None
                    and self._movement(debit, wallet, WalletTransactionDirection.DEBIT)
                    and debit.transaction_type == WalletTransactionType.DEBT_REPAYMENT
                    and debit.order_id is None and debit.session_id is None
                    and debit.reference_type == "wallet_topup"
                    and self._movement(credit, wallet, WalletTransactionDirection.CREDIT)
                    and credit.transaction_type == WalletTransactionType.TOPUP
                    and debit.idempotency_key == f"debt-repayment:{credit.id}"
                    and bool(credit.idempotency_key)
                    and allocation.idempotency_key == f"debt-allocation:{credit.id}:{debt.id}"
                    and 0 < allocation.amount <= whole_vnd(debit.amount) <= whole_vnd(credit.amount)
                    and aggregate == whole_vnd(debit.amount)
                    and whole_vnd(debit.balance_before) - whole_vnd(debit.balance_after) == whole_vnd(debit.amount)
                    and whole_vnd(credit.balance_after) - whole_vnd(credit.balance_before) == whole_vnd(credit.amount)
                    and debit.balance_before == credit.balance_after
                    and ((credit.metadata_json or {}).get("debt_repayment_enabled") is True
                         or (credit.metadata_json or {}).get("debt_settlement_enabled") is True)
                    and {"debt_id": str(debt.id), "amount": allocation.amount} in (credit.metadata_json or {}).get("debt_allocations", [])
                    and (debit.metadata_json or {}).get("topup_id") == str(credit.id))
            require(sum(row[7].amount for row in repayments.values()) == original - remaining)
            if remaining:
                expected = OrderPaymentStatus.PARTIALLY_PAID if charged + original - remaining else OrderPaymentStatus.UNPAID
                require(order.payment_status == expected and order.status == OrderStatus.CONFIRMED)
                require(debt.status in {DebtStatus.OPEN, DebtStatus.PARTIALLY_PAID, DebtStatus.WRITTEN_OFF})
            else:
                require(debt.status == DebtStatus.PAID and order.payment_status in {OrderPaymentStatus.PAID, OrderPaymentStatus.REFUNDED})
            require(final is not None and final.status in {"COMPLETED", "PAYMENT_REQUIRED"}
                    and order.idempotency_key == final.final_event_id)
        if order.payment_status == OrderPaymentStatus.REFUNDED:
            refunds = {row[6].id: row[6] for row in rows if row[6] is not None}
            require(len(refunds) == 1)
            reversal = next(iter(refunds.values()))
            require(self._movement(reversal, wallet, WalletTransactionDirection.CREDIT)
                    and whole_vnd(reversal.amount) == total and remaining == 0)
        else:
            require(not any(row[6] is not None for row in rows))
            if order.payment_status == OrderPaymentStatus.PAID:
                require(order.status == OrderStatus.COMPLETED)
        if final:
            require(final.status in {"COMPLETED", "PAYMENT_REQUIRED", "PAYMENT_FAILED"})
            self._physical(view)
        original_fields = dict(total=total, charged=charged, debt_original=original,
                               debt_id=str(debt.id) if debt else None, wallet_balance_after=after)
        saved = (final.response_json or {}) if final else {}
        for key, value in original_fields.items():
            if saved.get(key) is not None:
                require(type(saved[key]) is type(value) and saved[key] == value)
        view.fields.update(**original_fields, debt_remaining=remaining,
                           settlement_state="SETTLED_WITH_DEBT" if remaining else "FULLY_PAID")
        view.settled = True

    @staticmethod
    def _movement(transaction, wallet, direction):
        return (transaction.wallet_id == wallet.id and transaction.user_id == wallet.user_id
                and transaction.status == WalletTransactionStatus.COMPLETED and transaction.direction == direction)

    def verify_payable_order(self, session, final, order):
        """Recheck the original physical/cart proof before resuming payment."""
        self._physical(SettlementProjection(session, final, order, None, None))

    def _physical(self, view):
        session, final, order = view.session, view.final, view.order
        assertion = SessionFinalRequest.model_validate(final.payload_json)
        require = self._require
        require(assertion.session_id == session.id and assertion.final_event_id == final.final_event_id
                and assertion.final_status != "REVIEW_REQUIRED" and session.closed_at is not None
                and session.status in {ShoppingSessionStatus.PENDING_CHECKOUT, ShoppingSessionStatus.COMPLETED}
                and session.checkout_state not in {"review_required", "awaiting_events", "finalizing", "processing"})
        close = self.db.scalar(select(DeviceEvent).where(DeviceEvent.session_id == session.id,
            DeviceEvent.event_type == DeviceEventType.CHECKOUT_STARTED).order_by(DeviceEvent.created_at.desc()))
        require(close is not None and close.cabinet_id == session.cabinet_id
                and (close.payload_json or {}).get("lock_confirmed") is True
                and close.payload_json.get("door_closed_at_unix_ms") == assertion.door_closed_at_unix_ms)
        events = list(self.db.scalars(select(DeviceEvent).where(DeviceEvent.session_id == session.id,
            DeviceEvent.event_type == DeviceEventType.PRODUCT_INTERACTION).order_by(DeviceEvent.interaction_sequence)))
        require([e.interaction_sequence for e in events] == list(range(1, assertion.last_interaction_sequence + 1))
                and [e.event_id for e in events] == assertion.interaction_event_ids
                and all(e.cabinet_id == session.cabinet_id for e in events))
        version, complete = SessionCartService.authoritative_interaction_version(events)
        require(complete and version == assertion.cart_version)
        cart = SessionCartService(self.db).get_response(session.id, authoritative_only=True)
        items = {item.sku: item.quantity for item in cart.items} if cart else {}
        require(items == {item.sku: item.quantity for item in assertion.final_items})
        if order:
            require(cart is not None and whole_vnd(order.final_amount) == cart.subtotal
                    and {item.sku_snapshot: item.quantity for item in order.items} == items
                    and sum(item.line_total for item in order.items) == order.final_amount)
        else:
            require(not items)
        require(self.db.scalar(select(DeviceEvent.id).where(DeviceEvent.session_id == session.id,
            DeviceEvent.event_type == DeviceEventType.DOOR_CLOSED,
            DeviceEvent.payload_json["uncertain_events"].as_integer() > 0).limit(1)) is None)
