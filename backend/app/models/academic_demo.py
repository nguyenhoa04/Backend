"""Demo-only acknowledgements. Never referenced by official consent evidence."""
import sqlalchemy as sa
from app.models.base import Base


class AcademicDemoEnvironment(Base):
    __tablename__ = "academic_demo_environment"
    id = sa.Column(sa.Integer, primary_key=True)
    instance_id = sa.Column(sa.Uuid, nullable=False, unique=True)
    database_path = sa.Column(sa.Text, nullable=False)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    __table_args__ = (sa.CheckConstraint("id=1"),)


class AcademicDemoAcknowledgement(Base):
    __tablename__ = "academic_demo_acknowledgements"
    sequence = sa.Column(sa.Integer, primary_key=True, autoincrement=True)
    instance_id = sa.Column(sa.Uuid, sa.ForeignKey("academic_demo_environment.instance_id", ondelete="RESTRICT"), nullable=False)
    user_id = sa.Column(sa.Uuid, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    purpose = sa.Column(sa.String(24), nullable=False)
    version = sa.Column(sa.String(64), nullable=False)
    document_sha256 = sa.Column(sa.String(64), nullable=False)
    action = sa.Column(sa.String(24), nullable=False)
    recorded_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    __table_args__ = (
        sa.UniqueConstraint("user_id", "purpose", "version", "document_sha256", "action"),
        sa.CheckConstraint("length(document_sha256)=64 AND length(trim(version)) BETWEEN 1 AND 64"),
        sa.CheckConstraint("(purpose IN ('terms','privacy','purchase') AND action='demo_acknowledged') OR (purpose='research_preference' AND action IN ('demo_opt_in','demo_withdrawn'))"),
    )


def install_demo_guards(connection):
    if connection.dialect.name == "sqlite":
        for table in ("academic_demo_acknowledgements", "academic_demo_environment"):
            for operation in ("UPDATE", "DELETE"):
                connection.exec_driver_sql(
                    f"CREATE TRIGGER IF NOT EXISTS {table}_{operation.lower()}_immutable "
                    f"BEFORE {operation} ON {table} BEGIN SELECT RAISE(ABORT, 'Demo history is immutable'); END"
                )


@sa.event.listens_for(Base.metadata, "after_create")
def install_guards(target, connection, tables, **kwargs):
    if {"academic_demo_environment", "academic_demo_acknowledgements"}.issubset({t.name for t in tables}):
        install_demo_guards(connection)
