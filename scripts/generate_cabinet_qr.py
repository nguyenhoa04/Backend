"""
generate_cabinet_qr.py
======================
Tạo 2 mã QR cố định cho một cabinet:

  1. QR ĐĂNG KÝ  – dán cạnh tủ.
     Payload: {"type":"registration","registration_token":"<token_từ_DB>","cabinet_code":"<CODE>"}
     Flow: user quét → app parse → gọi POST /registration-qr/validate với token
           → backend xác nhận → app chuyển sang màn hình đăng ký.
     Token được tạo trong bảng registration_qr_tokens (vô thời hạn, tái sử dụng mãi).

  2. QR MỞ TỦ   – dán trên cửa tủ.
     Payload: {"type":"cabinet_access","cabinet_code":"<CODE>"}
     Flow: user đã đăng nhập quét → app gọi POST /sessions/request-unlock
           → backend tạo session AUTHORIZED → Pi polling phát hiện → UNLOCK.

Cách dùng:
    python -m scripts.generate_cabinet_qr CAB-DEMO-001
    python -m scripts.generate_cabinet_qr CAB-DEMO-001 --out-dir ./docs/qr
    python -m scripts.generate_cabinet_qr --list
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from secrets import token_urlsafe

try:
    import qrcode
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    print("❌ Thiếu thư viện. Hãy cài:")
    print("   pip install 'qrcode[pil]'")
    sys.exit(1)


# ── Thiết kế ─────────────────────────────────────────────────────────────────
CABINET_LABEL_HEIGHT = 110   # px cho thanh thông tin bên dưới QR
QR_BOX_SIZE         = 12     # px mỗi module QR
QR_BORDER           = 4      # số module trắng viền ngoài

# Màu QR Mở Tủ (indigo)
UNLOCK_QR_DARK   = (30, 27, 75)
UNLOCK_QR_LIGHT  = (238, 242, 255)
UNLOCK_BANNER_BG = (49, 46, 129)
UNLOCK_ACCENT    = (99, 102, 241)

# Màu QR Đăng Ký (emerald)
REG_QR_DARK      = (2, 44, 34)
REG_QR_LIGHT     = (236, 253, 245)
REG_BANNER_BG    = (6, 78, 59)
REG_ACCENT       = (52, 211, 153)


# ── Helpers vẽ ────────────────────────────────────────────────────────────────

def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "/System/Library/Fonts/Helvetica.ttc",
        "/System/Library/Fonts/Arial.ttf",
        "/System/Library/Fonts/SFNSText.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _make_qr_image(
    payload: str,
    qr_dark: tuple[int, int, int],
    qr_light: tuple[int, int, int],
) -> Image.Image:
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_H,
        box_size=QR_BOX_SIZE,
        border=QR_BORDER,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    return qr.make_image(fill_color=qr_dark, back_color=qr_light).convert("RGB")


def _add_banner(
    qr_img: Image.Image,
    title: str,
    subtitle: str,
    hint: str,
    banner_bg: tuple[int, int, int],
    accent: tuple[int, int, int],
    text_color: tuple[int, int, int] = (255, 255, 255),
    muted_color: tuple[int, int, int] = (180, 180, 200),
) -> Image.Image:
    qw, qh = qr_img.size
    canvas = Image.new("RGB", (qw, qh + CABINET_LABEL_HEIGHT), (255, 255, 255))
    canvas.paste(qr_img, (0, 0))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle([(0, qh), (qw, qh + CABINET_LABEL_HEIGHT)], fill=banner_bg)
    draw.rectangle([(0, qh), (qw, qh + 3)], fill=accent)
    cx = qw // 2
    draw.text((cx, qh + 20), title,    font=_load_font(22), fill=text_color,  anchor="mm")
    draw.text((cx, qh + 50), subtitle, font=_load_font(14), fill=muted_color, anchor="mm")
    draw.text((cx, qh + 78), hint,     font=_load_font(13), fill=accent,      anchor="mm")
    return canvas


# ── DB: tạo/tái dùng RegistrationQrToken ─────────────────────────────────────

def get_or_create_registration_token(cabinet_code: str) -> tuple[str, str, bool]:
    """
    Trả về (token_string, cabinet_name, created).
    Nếu đã có token ACTIVE không hết hạn → tái sử dụng (idempotent).
    """
    import app.db.base  # noqa – kéo theo tất cả models để SQLAlchemy mapping hoạt động
    from app.db.session import SessionLocal
    from sqlalchemy import select
    from app.models.cabinet import Cabinet, CabinetStatus
    from app.models.registration_qr_token import RegistrationQrToken, RegistrationQrTokenStatus

    db = SessionLocal()
    try:
        # Lấy cabinet
        cabinet = db.scalars(
            select(Cabinet).where(Cabinet.cabinet_code == cabinet_code)
        ).first()
        if cabinet is None:
            print(f"❌ Không tìm thấy cabinet '{cabinet_code}' trong database.")
            print("   Dùng --list để xem danh sách.")
            sys.exit(1)

        if cabinet.status != CabinetStatus.ACTIVE:
            print(f"⚠️  Cabinet '{cabinet_code}' status={cabinet.status.value} (không phải ACTIVE).")

        # Tìm token ACTIVE, vô thời hạn (expires_at IS NULL)
        existing = db.scalars(
            select(RegistrationQrToken).where(
                RegistrationQrToken.cabinet_id == cabinet.id,
                RegistrationQrToken.status == RegistrationQrTokenStatus.ACTIVE,
                RegistrationQrToken.expires_at.is_(None),
            )
        ).first()

        if existing:
            return existing.token, cabinet.name, False

        # Tạo mới – vô thời hạn, dùng lại vô hạn lần
        new_token = RegistrationQrToken(
            cabinet_id=cabinet.id,
            token=token_urlsafe(48),   # 64-char URL-safe string
            expires_at=None,
            max_uses=None,
        )
        db.add(new_token)
        db.commit()
        db.refresh(new_token)
        return new_token.token, cabinet.name, True
    finally:
        db.close()


# ── Tạo ảnh QR ───────────────────────────────────────────────────────────────

def generate_unlock_qr(cabinet_code: str, cabinet_name: str, out_path: Path) -> None:
    """QR Mở Tủ – dán TRÊN CỬA tủ. Yêu cầu user đã đăng nhập."""
    # type "cabinet_access" – khớp với _normalizeType() trong qr_parser.dart
    payload = json.dumps(
        {"type": "cabinet_access", "cabinet_code": cabinet_code},
        separators=(",", ":"),
    )
    qr_img = _make_qr_image(payload, UNLOCK_QR_DARK, UNLOCK_QR_LIGHT)
    final  = _add_banner(
        qr_img,
        title    = f"\U0001f513  {cabinet_name}",
        subtitle = f"Code: {cabinet_code}  \u2022  Qu\u00e9t \u0111\u1ec3 m\u1edf c\u1eeda t\u1ee7",
        hint     = "\u0110\u0103ng nh\u1eadp app \u2192 Qu\u00e9t QR \u2192 M\u1edf t\u1ee7",
        banner_bg= UNLOCK_BANNER_BG,
        accent   = UNLOCK_ACCENT,
    )
    final.save(str(out_path), format="PNG", dpi=(300, 300))
    print(f"  \u2705 QR M\u1edf T\u1ee7     \u2192 {out_path}")
    print(f"     Payload : {payload}")


def generate_registration_qr(
    cabinet_code: str,
    cabinet_name: str,
    reg_token: str,
    out_path: Path,
) -> None:
    """QR Đăng Ký – dán CẠNH tủ. Nhúng token backend để validate."""
    # Payload gồm:
    #   type               → "registration" (qr_parser.dart nhận ra)
    #   registration_token → token từ DB (map sang ScannedQrContent.registrationToken)
    #   cabinet_code       → code (map sang ScannedQrContent.cabinetRef)
    payload = json.dumps(
        {
            "type": "registration",
            "registration_token": reg_token,
            "cabinet_code": cabinet_code,
        },
        separators=(",", ":"),
    )
    qr_img = _make_qr_image(payload, REG_QR_DARK, REG_QR_LIGHT)
    final  = _add_banner(
        qr_img,
        title    = "\U0001f4f1  \u0110\u0103ng k\u00fd t\u00e0i kho\u1ea3n",
        subtitle = f"T\u1ee7: {cabinet_name}  \u2022  {cabinet_code}",
        hint     = "Qu\u00e9t \u0111\u1ec3 t\u1ea3i app & t\u1ea1o t\u00e0i kho\u1ea3n",
        banner_bg= REG_BANNER_BG,
        accent   = REG_ACCENT,
    )
    final.save(str(out_path), format="PNG", dpi=(300, 300))
    print(f"  \u2705 QR \u0110\u0103ng K\u00fd   \u2192 {out_path}")
    print(f"     Token   : {reg_token[:24]}...")
    print(f"     Payload : {{\"type\":\"registration\",\"registration_token\":\"...\",\"cabinet_code\":\"{cabinet_code}\"}}")


# ── CLI ───────────────────────────────────────────────────────────────────────

def list_cabinets() -> None:
    import app.db.base  # noqa
    from app.db.session import SessionLocal
    from sqlalchemy import select
    from app.models.cabinet import Cabinet
    from app.models.registration_qr_token import RegistrationQrToken, RegistrationQrTokenStatus

    db = SessionLocal()
    try:
        cabinets = db.scalars(select(Cabinet)).all()
        if not cabinets:
            print("Chưa có cabinet nào trong database.")
            return
        print(f"\n{'CODE':<22} {'NAME':<32} {'STATUS':<12} REG_TOKEN")
        print("─" * 80)
        for c in cabinets:
            tok = db.scalars(
                select(RegistrationQrToken).where(
                    RegistrationQrToken.cabinet_id == c.id,
                    RegistrationQrToken.status == RegistrationQrTokenStatus.ACTIVE,
                    RegistrationQrToken.expires_at.is_(None),
                )
            ).first()
            tok_info = f"{tok.token[:16]}..." if tok else "(none)"
            print(f"{c.cabinet_code:<22} {c.name:<32} {c.status.value:<12} {tok_info}")
        print()
    finally:
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Tạo 2 mã QR tĩnh (Registration + Unlock) cho một cabinet.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "cabinet_code",
        nargs="?",
        metavar="CABINET_CODE",
        help="Cabinet code (ví dụ: CAB-DEMO-001). Dùng --list để xem.",
    )
    parser.add_argument(
        "--out-dir", "-d",
        metavar="DIR",
        default=".",
        help="Thư mục xuất ảnh QR (mặc định: thư mục hiện tại).",
    )
    parser.add_argument(
        "--list", "-l",
        action="store_true",
        help="Liệt kê tất cả cabinet và trạng thái registration token.",
    )
    args = parser.parse_args()

    if args.list:
        list_cabinets()
        return

    if not args.cabinet_code:
        parser.print_help()
        print("\n❌ Vui lòng cung cấp CABINET_CODE, hoặc dùng --list.")
        sys.exit(1)

    cabinet_code = args.cabinet_code.strip()
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_code = cabinet_code.replace("/", "_").replace(" ", "_")

    # 1. Lấy hoặc tạo registration token trong DB
    reg_token, cabinet_name, created = get_or_create_registration_token(cabinet_code)

    print(f"\n🏷️  Cabinet : {cabinet_name}")
    print(f"🔑  Code    : {cabinet_code}")
    print(f"🗄️  Reg token: {'✨ Mới tạo' if created else '♻️  Tái dùng'} ({reg_token[:16]}...)")
    print(f"📂  Output  : {out_dir.resolve()}\n")

    unlock_path = out_dir / f"qr_unlock_{safe_code}.png"
    reg_path    = out_dir / f"qr_registration_{safe_code}.png"

    # 2. Tạo ảnh
    generate_unlock_qr(cabinet_code, cabinet_name, unlock_path)
    generate_registration_qr(cabinet_code, cabinet_name, reg_token, reg_path)

    print(f"\n📋 Hướng dẫn in:")
    print(f"   • QR Mở Tủ   [{unlock_path.name}]  → In ≥ 6×6 cm, dán TRÊN CỬA tủ.")
    print(f"   • QR Đăng Ký [{reg_path.name}] → In ≥ 6×6 cm, dán CẠNH tủ.")
    print(f"   Độ phân giải: 300 DPI – phù hợp in A5 hoặc nhỏ hơn.\n")


if __name__ == "__main__":
    main()
