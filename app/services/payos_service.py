import logging
import re
import secrets
from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import urlparse
from uuid import UUID

from pydantic import ValidationError
from payos import APIError, WebhookError
from payos.types import CreatePaymentLinkRequest, ItemData
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import (
    BusinessValidationError,
    ConflictError,
    InvalidPayosWebhookError,
    NotFoundError,
    PayosGatewayError,
    PayosNotConfiguredError,
)
from app.models.order import Order, OrderPaymentStatus, OrderStatus
from app.models.payos_payment import PayosPayment, PayosPaymentStatus
from app.models.shopping_session import ShoppingSessionStatus
from app.repositories.order_repository import OrderRepository
from app.repositories.payos_payment_repository import PayosPaymentRepository, as_utc
from app.repositories.session_repository import SessionRepository
from app.repositories.user_repository import UserRepository
from app.services.payos_client import build_payos_client, payos_partner_headers


logger = logging.getLogger(__name__)

PAYOS_ORDER_CODE_MAX = 2_147_483_647
PAYOS_DESCRIPTION_LIMIT = 25
SUCCESS_CODE = "00"
REUSABLE_STATUSES = {
    PayosPaymentStatus.PENDING,
    PayosPaymentStatus.PROCESSING,
    PayosPaymentStatus.UNDERPAID,
}
REMOTE_STATUSES = {
    "PENDING": PayosPaymentStatus.PENDING,
    "PROCESSING": PayosPaymentStatus.PROCESSING,
    "UNDERPAID": PayosPaymentStatus.UNDERPAID,
    "PAID": PayosPaymentStatus.PAID,
    "CANCELLED": PayosPaymentStatus.CANCELLED,
    "EXPIRED": PayosPaymentStatus.EXPIRED,
    "FAILED": PayosPaymentStatus.FAILED,
}
_DESCRIPTION_CLEANER = re.compile(r"[^A-Za-z0-9 ]+")


class PayosService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.order_repository = OrderRepository(db)
        self.payment_repository = PayosPaymentRepository(db)
        self.session_repository = SessionRepository(db)
        self.user_repository = UserRepository(db)

    def create_payment_link(
        self,
        order_id: UUID,
        *,
        description: str | None = None,
        return_url: str | None = None,
        cancel_url: str | None = None,
    ) -> tuple[PayosPayment, bool]:
        self._ensure_configured()
        order = self._get_payable_order(order_id)
        existing = self.payment_repository.get_current_by_order_id(order.id)
        if existing and self._is_reusable(existing):
            return existing, False

        amount = self._vnd_amount(order.final_amount)
        if order.currency != "VND":
            raise BusinessValidationError("PayOS payments require VND.")

        payos_order_code = self._allocate_order_code()
        transfer_description = self._transfer_description(payos_order_code, description)
        resolved_return_url = self._absolute_url(return_url or settings.PAYOS_RETURN_URL, "return")
        resolved_cancel_url = self._absolute_url(cancel_url or settings.PAYOS_CANCEL_URL, "cancel")
        expired_at = self._expiry_timestamp()
        buyer = self.user_repository.get_by_id(order.user_id)

        request = CreatePaymentLinkRequest(
            order_code=payos_order_code,
            amount=amount,
            description=transfer_description,
            return_url=resolved_return_url,
            cancel_url=resolved_cancel_url,
            items=self._items(order),
            buyer_name=buyer.full_name if buyer else None,
            buyer_email=buyer.email if buyer else None,
            buyer_phone=buyer.phone_number if buyer else None,
            expired_at=expired_at,
        )
        response = self._call_payos(
            lambda client, headers: client.payment_requests.create(payment_data=request, extra_headers=headers)
        )

        payment = PayosPayment(
            order_id=order.id,
            payos_order_code=response.order_code,
            payment_link_id=response.payment_link_id,
            amount=response.amount,
            description=response.description[:PAYOS_DESCRIPTION_LIMIT],
            status=REMOTE_STATUSES.get(response.status, PayosPaymentStatus.PENDING),
            checkout_url=response.checkout_url,
            qr_code=response.qr_code,
            bank_bin=response.bin,
            account_number=response.account_number,
            account_name=response.account_name,
            currency=response.currency or "VND",
            expired_at=self._from_timestamp(response.expired_at or expired_at),
        )
        try:
            self.payment_repository.create(payment)
            self.db.commit()
            self.db.refresh(payment)
        except IntegrityError as exc:
            self.db.rollback()
            raise ConflictError("Could not store the payOS payment link.") from exc
        return payment, True

    def get_payment_link(self, order_id: UUID) -> PayosPayment:
        order = self.order_repository.get_by_id(order_id)
        if not order:
            raise NotFoundError("Order not found.")
        payment = self.payment_repository.get_current_by_order_id(order.id)
        if not payment:
            raise NotFoundError("PayOS payment link not found.")
        if payment.fulfilled:
            return payment

        link = self._call_payos(
            lambda client, headers: client.payment_requests.get(
                payment.payment_link_id or payment.payos_order_code,
                extra_headers=headers,
            )
        )
        self._apply_remote_link(payment, link)
        self.db.commit()
        self.db.refresh(payment)
        return payment

    def cancel_payment_link(self, order_id: UUID, cancellation_reason: str | None = None) -> PayosPayment:
        order = self.order_repository.get_by_id(order_id)
        if not order:
            raise NotFoundError("Order not found.")
        payment = self.payment_repository.get_current_by_order_id(order.id)
        if not payment:
            raise NotFoundError("PayOS payment link not found.")
        if payment.fulfilled or payment.status == PayosPaymentStatus.PAID:
            raise ConflictError("A paid payOS payment link cannot be cancelled.")
        if payment.status == PayosPaymentStatus.AMOUNT_MISMATCH:
            raise ConflictError("This payOS payment needs manual review and cannot be cancelled.")
        if payment.status in {PayosPaymentStatus.CANCELLED, PayosPaymentStatus.EXPIRED}:
            return payment

        try:
            link = self._call_payos(
                lambda client, headers: client.payment_requests.cancel(
                    payment.payment_link_id or payment.payos_order_code,
                    cancellation_reason,
                    extra_headers=headers,
                )
            )
        except PayosGatewayError:
            link = self._call_payos(
                lambda client, headers: client.payment_requests.get(
                    payment.payment_link_id or payment.payos_order_code,
                    extra_headers=headers,
                )
            )
            if link.status not in {"CANCELLED", "EXPIRED"}:
                raise

        self._apply_remote_link(payment, link)
        if cancellation_reason and not payment.cancellation_reason:
            payment.cancellation_reason = cancellation_reason
        self.payment_repository.update(payment)
        self.db.commit()
        self.db.refresh(payment)
        return payment

    def confirm_webhook(self, webhook_url: str) -> dict[str, str]:
        resolved_url = self._absolute_url(webhook_url, "webhook")
        response = self._call_payos(lambda client, headers: client.webhooks.confirm(resolved_url, extra_headers=headers))
        return {
            "webhook_url": response.webhook_url,
            "account_name": response.account_name,
            "account_number": response.account_number,
            "name": response.name,
            "short_name": response.short_name,
        }

    def handle_webhook(self, payload: bytes | str) -> dict[str, bool]:
        data = self._verify_webhook(payload)
        payment = self.payment_repository.get_by_order_code(data.order_code)
        if not payment:
            logger.info("Ignoring payOS webhook for unknown order code %s.", data.order_code)
            return {"success": True}
        if payment.fulfilled:
            return {"success": True}
        if payment.payment_link_id and data.payment_link_id and payment.payment_link_id != data.payment_link_id:
            logger.warning(
                "Ignoring payOS webhook for order code %s because payment link id does not match.",
                data.order_code,
            )
            return {"success": True}

        payment.metadata_json = {
            "counter_account_bank_id": data.counter_account_bank_id,
            "counter_account_bank_name": data.counter_account_bank_name,
            "counter_account_name": data.counter_account_name,
            "counter_account_number": data.counter_account_number,
            "virtual_account_name": data.virtual_account_name,
            "virtual_account_number": data.virtual_account_number,
            "code": data.code,
            "desc": data.desc,
        }
        payment.reference = data.reference or payment.reference
        payment.transaction_date_time = data.transaction_date_time or payment.transaction_date_time
        payment.paid_amount = data.amount

        if data.currency and data.currency != "VND":
            payment.status = PayosPaymentStatus.FAILED
            payment.failure_reason = "PayOS currency was not VND."
        elif data.code != SUCCESS_CODE:
            payment.status = PayosPaymentStatus.FAILED
            payment.failure_reason = data.desc or "payOS reported an unsuccessful payment."
        elif data.amount != payment.amount:
            payment.status = PayosPaymentStatus.AMOUNT_MISMATCH
            payment.failure_reason = (
                f"payOS paid {data.amount} VND, but the order amount is {payment.amount} VND."
            )
        else:
            self._settle_order(payment, reference=data.reference, transaction_date_time=data.transaction_date_time)

        self.payment_repository.update(payment)
        self.db.commit()
        return {"success": True}

    def _verify_webhook(self, payload: bytes | str):
        if not payload:
            raise InvalidPayosWebhookError("Invalid payOS webhook.")
        try:
            client = build_payos_client()
            return client.webhooks.verify(payload)
        except PayosNotConfiguredError:
            raise
        except (WebhookError, ValidationError) as exc:
            raise InvalidPayosWebhookError("Invalid payOS webhook.") from exc

    def _settle_order(
        self,
        payment: PayosPayment,
        *,
        reference: str | None,
        transaction_date_time: str | None,
    ) -> None:
        order = payment.order or self.order_repository.get_by_id(payment.order_id)
        if not order:
            raise NotFoundError("Order not found.")

        now = datetime.now(timezone.utc)
        payment.status = PayosPaymentStatus.PAID
        payment.reference = reference or payment.reference
        payment.transaction_date_time = transaction_date_time or payment.transaction_date_time
        payment.paid_at = payment.paid_at or now
        payment.paid_amount = payment.amount

        if order.payment_status == OrderPaymentStatus.PAID:
            payment.failure_reason = "Order was already paid."
            return
        if order.payment_status == OrderPaymentStatus.REFUNDED or order.status == OrderStatus.CANCELLED:
            payment.failure_reason = "Order can no longer be settled."
            return

        payment.fulfilled = True
        payment.failure_reason = None
        order.payment_status = OrderPaymentStatus.PAID
        order.status = OrderStatus.COMPLETED
        self.order_repository.update(order)

        if order.shopping_session:
            order.shopping_session.status = ShoppingSessionStatus.COMPLETED
            order.shopping_session.completed_at = now
            self.session_repository.update(order.shopping_session)

    def _apply_remote_link(self, payment: PayosPayment, link) -> None:
        if payment.fulfilled:
            return

        remote_status = REMOTE_STATUSES.get(link.status, PayosPaymentStatus.PROCESSING)
        if payment.status in {PayosPaymentStatus.AMOUNT_MISMATCH, PayosPaymentStatus.FAILED} and remote_status in {
            PayosPaymentStatus.PENDING,
            PayosPaymentStatus.PROCESSING,
            PayosPaymentStatus.UNDERPAID,
        }:
            payment.paid_amount = link.amount_paid
            return

        payment.paid_amount = link.amount_paid
        if link.cancellation_reason:
            payment.cancellation_reason = link.cancellation_reason
        if link.transactions:
            latest = link.transactions[-1]
            payment.reference = latest.reference or payment.reference
            payment.transaction_date_time = latest.transaction_date_time or payment.transaction_date_time

        if (
            remote_status == PayosPaymentStatus.PAID
            and link.amount == payment.amount
            and link.amount_paid >= payment.amount
        ):
            reference = link.transactions[-1].reference if link.transactions else payment.reference
            transaction_date_time = (
                link.transactions[-1].transaction_date_time if link.transactions else payment.transaction_date_time
            )
            self._settle_order(payment, reference=reference, transaction_date_time=transaction_date_time)
            return

        if remote_status == PayosPaymentStatus.PAID and link.amount != payment.amount:
            payment.status = PayosPaymentStatus.AMOUNT_MISMATCH
            payment.failure_reason = (
                f"payOS amount {link.amount} VND does not match the order amount {payment.amount} VND."
            )
            return

        payment.status = remote_status

    def _get_payable_order(self, order_id: UUID) -> Order:
        order = self.order_repository.get_by_id(order_id)
        if not order:
            raise NotFoundError("Order not found.")
        if order.payment_status == OrderPaymentStatus.PAID:
            raise ConflictError("Order has already been paid.")
        if order.payment_status == OrderPaymentStatus.REFUNDED:
            raise ConflictError("Refunded orders cannot be paid.")
        if order.status == OrderStatus.CANCELLED:
            raise ConflictError("Cancelled orders cannot be paid.")
        return order

    def _is_reusable(self, payment: PayosPayment) -> bool:
        if not payment.checkout_url or payment.status not in REUSABLE_STATUSES:
            return False
        if payment.status != PayosPaymentStatus.PENDING:
            return True
        expires_at = as_utc(payment.expired_at)
        return expires_at is None or expires_at > datetime.now(timezone.utc)

    def _allocate_order_code(self) -> int:
        for _ in range(5):
            code = secrets.randbelow(PAYOS_ORDER_CODE_MAX - 1) + 1
            if not self.payment_repository.order_code_exists(code):
                return code
        raise ConflictError("Could not allocate a payOS order code.")

    def _transfer_description(self, payos_order_code: int, requested: str | None) -> str:
        max_length = min(max(settings.PAYOS_DESCRIPTION_MAX_LENGTH, 1), PAYOS_DESCRIPTION_LIMIT)
        cleaned = ""
        if requested:
            cleaned = _DESCRIPTION_CLEANER.sub("", requested)
            cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if not cleaned:
            cleaned = f"DH{payos_order_code}"
        return cleaned[:max_length]

    def _ensure_configured(self) -> None:
        build_payos_client()

    def _absolute_url(self, value: str | None, label: str) -> str:
        candidate = (value or "").strip()
        if not candidate:
            raise PayosNotConfiguredError(f"PayOS {label} URL must be configured.")
        parsed = urlparse(candidate)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise BusinessValidationError(f"PayOS {label} URL must be an absolute http(s) URL.")
        return candidate

    def _expiry_timestamp(self) -> int:
        minutes = settings.PAYOS_PAYMENT_LINK_TTL_MINUTES
        if minutes <= 0:
            minutes = 15
        return int(datetime.now(timezone.utc).timestamp()) + minutes * 60

    def _from_timestamp(self, timestamp: int | None) -> datetime | None:
        if not timestamp:
            return None
        return datetime.fromtimestamp(timestamp, tz=timezone.utc)

    def _vnd_amount(self, amount: Decimal) -> int:
        if amount != amount.to_integral_value():
            raise BusinessValidationError("PayOS only accepts whole-number VND amounts.")
        value = int(amount)
        if value <= 0:
            raise BusinessValidationError("PayOS amount must be greater than zero.")
        return value

    def _items(self, order: Order) -> list[ItemData] | None:
        items: list[ItemData] = []
        for item in order.items:
            if item.unit_price != item.unit_price.to_integral_value():
                continue
            price = int(item.unit_price)
            if price <= 0:
                continue
            items.append(
                ItemData(
                    name=item.product_name_snapshot[:100],
                    quantity=item.quantity,
                    price=price,
                    unit="pcs",
                )
            )
        return items or None

    def _call_payos(self, operation):
        headers = payos_partner_headers()
        try:
            client = build_payos_client()
            return operation(client, headers)
        except PayosNotConfiguredError:
            raise
        except APIError as exc:
            message = exc.error_desc or "payOS request failed."
            raise PayosGatewayError(message) from exc
