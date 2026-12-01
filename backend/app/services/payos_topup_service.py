"""Verified external funding -> existing wallet/debt ledger, one atomic credit."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import secrets
from uuid import UUID

from payos.types import CreatePaymentLinkRequest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import BusinessValidationError, ConflictError, InvalidPayosWebhookError, NotFoundError, PayosGatewayError
from app.models.payos_topup import PayosTopup, PayosTopupStatus as State, UNRESOLVED_TOPUP_STATUSES
from app.repositories.wallet_repository import WalletRepository
from app.services.payos_service import PayosService
from app.services.transaction_lock import lock_row
from app.services.wallet_service import WalletService


TOPUP_CODE_MIN = 2_147_483_648  # Order-payment codes occupy the lower Int32 range.
TOPUP_CODE_MAX = 4_294_967_295


def now():
    return datetime.now(timezone.utc)


def base36(value):
    result = ""
    while value:
        value, digit = divmod(value, 36)
        result = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"[digit] + result
    return result or "0"


class PayosTopupService:
    def __init__(self, db: Session):
        self.db = db
        self.wallets = WalletRepository(db)
        self.gateway = PayosService(db)

    def get(self, identity):
        row = self.db.get(PayosTopup, identity)
        if row is None:
            raise NotFoundError("PayOS wallet top-up not found.")
        return row

    def pending(self, user_id):
        return self.db.scalar(select(PayosTopup).where(PayosTopup.user_id == user_id,
            PayosTopup.status.in_(UNRESOLVED_TOPUP_STATUSES)).order_by(PayosTopup.created_at.desc()).limit(1))

    def _lock(self, identity):
        candidate = self.get(identity)
        wallet = self.wallets.get_by_user_id_for_update(candidate.user_id)
        if wallet is None or wallet.id != candidate.wallet_id:
            raise ConflictError("Top-up wallet identity is inconsistent.")
        return lock_row(self.db, PayosTopup, identity), wallet

    def create(self, user_id: UUID, *, amount: int, note: str | None, key: str):
        if type(amount) is not int or not 2000 <= amount <= 2_147_483_647:
            raise BusinessValidationError("Wallet top-up must be a whole VND amount from 2000 to 2147483647.")
        if not key or len(key) > 128:
            raise BusinessValidationError("A stable Idempotency-Key of at most 128 characters is required.")
        note = (note or "").strip() or None
        wallet = self.wallets.get_by_user_id_for_update(user_id)
        if wallet is None:
            raise NotFoundError("Wallet not found for this user.")
        existing = self.db.scalar(select(PayosTopup).where(PayosTopup.user_id == user_id,
            PayosTopup.idempotency_key == key))
        if existing:
            if existing.amount != amount or existing.note != note:
                raise ConflictError("Idempotency-Key is already used for another top-up payload.")
            if existing.status != State.CREATING:
                if not existing.credited and existing.status not in {State.CANCELLED, State.EXPIRED}:
                    self.gateway._ensure_configured()
                    self._check_channel(existing)
                return existing
            identity = existing.id
        else:
            WalletService._validate_wallet_for_money_movement(wallet)
            if wallet.currency != "VND":
                raise BusinessValidationError("PayOS wallet top-ups require a VND wallet.")
            if wallet.balance + Decimal(amount) > Decimal(9999999999):
                raise BusinessValidationError("Requested top-up exceeds wallet capacity.")
            if self.pending(user_id):
                raise ConflictError("Resolve the pending payOS top-up before creating another.")
            self.gateway._ensure_configured()
            self.gateway._absolute_url(settings.PAYOS_RETURN_URL, "return")
            self.gateway._absolute_url(settings.PAYOS_CANCEL_URL, "cancel")
            for _ in range(8):
                code = secrets.randbelow(TOPUP_CODE_MAX - TOPUP_CODE_MIN + 1) + TOPUP_CODE_MIN
                if not self.db.scalar(select(PayosTopup.id).where(PayosTopup.payos_order_code == code)):
                    break
            else:
                raise ConflictError("Could not allocate a payOS top-up code.")
            existing = PayosTopup(user_id=user_id, wallet_id=wallet.id, idempotency_key=key,
                payos_order_code=code, amount=amount, note=note, description="N" + base36(code),
                is_sandbox=settings.PAYOS_SANDBOX, created_at=now(),
                expired_at=now() + timedelta(minutes=settings.PAYOS_PAYMENT_LINK_TTL_MINUTES))
            self.db.add(existing)
            self.db.flush()
            identity = existing.id
        # Reserve the stable provider code BEFORE the external side effect. A
        # retry after a crash uses this same code, never a second payment link.
        self.db.commit()
        topup, wallet = self._lock(identity)
        if topup.status != State.CREATING:
            return topup
        self._check_channel(topup)
        WalletService._validate_wallet_for_money_movement(wallet)
        if topup.expired_at.replace(tzinfo=timezone.utc) < now():
            topup.expired_at = now() + timedelta(minutes=settings.PAYOS_PAYMENT_LINK_TTL_MINUTES)
        return_url = self.gateway._absolute_url(settings.PAYOS_RETURN_URL, "return")
        cancel_url = self.gateway._absolute_url(settings.PAYOS_CANCEL_URL, "cancel")
        request = CreatePaymentLinkRequest(order_code=topup.payos_order_code, amount=topup.amount,
            description=topup.description, return_url=return_url, cancel_url=cancel_url,
            expired_at=int(topup.expired_at.replace(tzinfo=timezone.utc).timestamp()))
        credited = False
        try:
            response = self.gateway._call_payos(lambda client, headers:
                client.payment_requests.create(payment_data=request, extra_headers=headers))
            if (response.order_code != topup.payos_order_code or response.amount != topup.amount
                    or response.currency != "VND" or not response.payment_link_id):
                raise PayosGatewayError("payOS returned an unexpected top-up identity or amount.")
            topup.payment_link_id = response.payment_link_id
            topup.checkout_url, topup.qr_code = response.checkout_url, response.qr_code
            topup.account_name, topup.account_number, topup.bank_bin = response.account_name, response.account_number, response.bin
            topup.status = State.PENDING
            topup.failure_reason = None
        except PayosGatewayError:
            # A timed-out or duplicate create may already exist at payOS. The
            # signed GET response recovers its identity/status using our code.
            try:
                remote = self.gateway._call_payos(lambda client, headers:
                    client.payment_requests.get(topup.payos_order_code, extra_headers=headers))
                credited = self._apply_remote(topup, wallet, remote)
            except PayosGatewayError as exc:
                topup.failure_reason = "Payment link creation is uncertain; retry the same request."
                self.db.commit()
                raise PayosGatewayError(topup.failure_reason) from exc
        self.db.commit()
        self._publish(topup, credited)
        return topup

    def refresh(self, identity):
        topup, wallet = self._lock(identity)
        if topup.credited:
            return topup
        self._check_channel(topup)
        remote = self.gateway._call_payos(lambda client, headers:
            client.payment_requests.get(topup.payment_link_id or topup.payos_order_code, extra_headers=headers))
        credited = self._apply_remote(topup, wallet, remote)
        self.db.commit()
        self._publish(topup, credited)
        return topup

    def cancel(self, identity, reason=None):
        topup, wallet = self._lock(identity)
        if topup.credited or topup.status == State.PAID or topup.paid_amount:
            raise ConflictError("Received payOS funds require review and cannot be cancelled here.")
        if topup.status in {State.CANCELLED, State.EXPIRED}:
            return topup
        self._check_channel(topup)
        try:
            remote = self.gateway._call_payos(lambda client, headers: client.payment_requests.cancel(
                topup.payment_link_id or topup.payos_order_code, reason, extra_headers=headers))
        except PayosGatewayError:
            remote = self.gateway._call_payos(lambda client, headers: client.payment_requests.get(
                topup.payment_link_id or topup.payos_order_code, extra_headers=headers))
        credited = self._apply_remote(topup, wallet, remote)
        if topup.status == State.CANCELLED:
            topup.cancellation_reason = reason or remote.cancellation_reason
        self.db.commit()
        self._publish(topup, credited)
        return topup

    def handle_verified_webhook(self, data):
        candidate = self.db.scalar(select(PayosTopup).where(PayosTopup.payos_order_code == data.order_code))
        if candidate is None:
            return {"success": True}  # Also acknowledges channel-confirmation samples.
        if data.amount < 0:
            raise InvalidPayosWebhookError("Invalid payOS top-up amount.")
        topup, wallet = self._lock(candidate.id)
        if topup.credited:
            return {"success": True}
        self._check_channel(topup)
        if not data.payment_link_id or (topup.payment_link_id and topup.payment_link_id != data.payment_link_id):
            raise InvalidPayosWebhookError("Unexpected payOS top-up link identity.")
        if topup.paid_amount and data.amount < topup.paid_amount:
            return {"success": True}  # A stale notification cannot erase received funds.
        topup.payment_link_id = data.payment_link_id
        topup.reference, topup.transaction_date_time = data.reference, data.transaction_date_time
        topup.paid_amount = data.amount
        credited = False
        if data.currency != "VND" or data.code != "00":
            topup.status, topup.failure_reason = State.FAILED, "Payment was not a successful VND transfer."
        elif data.amount != topup.amount:
            topup.status, topup.failure_reason = State.AMOUNT_MISMATCH, "Received amount needs manual review."
        else:
            credited = self._credit(topup, wallet)
        self.db.commit()
        self._publish(topup, credited)
        return {"success": True}

    def _apply_remote(self, topup, wallet, remote):
        if (remote.order_code != topup.payos_order_code or not remote.id
                or (topup.payment_link_id and topup.payment_link_id != remote.id)):
            raise PayosGatewayError("Unexpected payOS top-up link identity.")
        if remote.amount_paid < 0:
            raise PayosGatewayError("Invalid payOS received amount.")
        topup.payment_link_id = remote.id
        if not topup.checkout_url:
            # GET has no qrCode/checkoutUrl. Recover the documented hosted link
            # from the SIGNED provider identity, without inventing bank QR data.
            base = (settings.PAYOS_BASE_URL or "http://127.0.0.1:8787").rstrip("/")
            topup.checkout_url = (f"{base}/sandbox/checkout/{remote.id}" if topup.is_sandbox
                                 else f"https://pay.payos.vn/web/{remote.id}")
        if remote.amount != topup.amount:
            topup.status, topup.failure_reason = State.AMOUNT_MISMATCH, "Provider amount needs manual review."
            return False
        if topup.credited or (topup.paid_amount and remote.amount_paid < topup.paid_amount):
            return False
        topup.paid_amount = remote.amount_paid
        if remote.transactions:
            topup.reference = remote.transactions[-1].reference
            topup.transaction_date_time = remote.transactions[-1].transaction_date_time
        if remote.status == "PAID":
            if remote.amount_paid == topup.amount:
                return self._credit(topup, wallet)
            topup.status, topup.failure_reason = State.AMOUNT_MISMATCH, "Received amount needs manual review."
        elif remote.status in {"CANCELLED", "EXPIRED"} and remote.amount_paid:
            topup.status, topup.failure_reason = State.AMOUNT_MISMATCH, "Closed link has received funds; manual review required."
        elif topup.status in {State.AMOUNT_MISMATCH, State.FAILED, State.PAID} and remote.status not in {"CANCELLED", "EXPIRED"}:
            pass
        else:
            topup.status = State(remote.status) if remote.status in State._value2member_map_ else State.PROCESSING
            topup.failure_reason = None
        return False

    def _credit(self, topup, wallet):
        if topup.credited:
            return False
        topup.status, topup.paid_at = State.PAID, topup.paid_at or now()
        topup.paid_amount = topup.amount
        try:
            with self.db.begin_nested():
                if wallet.currency != "VND" or wallet.balance + Decimal(topup.amount) > Decimal(9999999999):
                    raise BusinessValidationError("Wallet currency or capacity prevents this credit.")
                wallet, transaction = WalletService(self.db).topup_wallet(topup.user_id, Decimal(topup.amount),
                    description=f"PayOS wallet top-up {topup.description}",
                    idempotency_key=f"payos-topup:{topup.id}", commit=False,
                    funding_source="payos_topup", funding_reference=topup.id)
                topup.wallet_transaction_id = transaction.id
                topup.wallet_balance_after = wallet.balance
                topup.debt_applied = int(transaction.balance_after - wallet.balance)
                topup.credited_at, topup.status, topup.failure_reason = now(), State.CREDITED, None
                self.db.flush()
        except (BusinessValidationError, ConflictError, NotFoundError) as exc:
            topup.status, topup.failure_reason = State.PAID, f"Received funds require review: {exc}"
            return False
        return True

    @staticmethod
    def _check_channel(topup):
        if topup.is_sandbox != settings.PAYOS_SANDBOX:
            raise ConflictError("Top-up belongs to another payOS environment.")

    def _publish(self, topup, credited):
        if credited:
            service = WalletService(self.db)
            service.publish_balance(topup.user_id)
            service.publish_settlements(topup.transaction)
