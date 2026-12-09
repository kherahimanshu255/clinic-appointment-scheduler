from datetime import datetime, timezone
from sqlalchemy import (
    Column, Integer, String, Boolean, Date, Time, DateTime, Text, ForeignKey
)
from sqlalchemy.orm import relationship
from app.database import Base


def utcnow():
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=False)
    email = Column(String(150), unique=True, index=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(20), nullable=False)  # 'front_desk' or 'provider'
    specialty = Column(String(100), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow)


class Appointment(Base):
    __tablename__ = "appointments"

    id = Column(Integer, primary_key=True, index=True)
    provider_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    slot_date = Column(Date, nullable=False, index=True)
    start_time = Column(Time, nullable=False)
    visit_type = Column(String(60), nullable=True, default="Initial Consultation")
    room_name = Column(String(60), nullable=True)
    duration_mins = Column(Integer, nullable=False, default=30)
    is_archived = Column(Boolean, default=False, nullable=False)

    # Populated once a patient books the slot
    patient_name = Column(String(150), nullable=True, index=True)
    patient_contact = Column(String(100), nullable=True)
    status = Column(String(20), nullable=False, default="open", index=True)
    # Valid statuses: open, requested, confirmed, checked_in, completed, no_show, cancelled
    cancel_reason = Column(Text, nullable=True)
    alert_dismissed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow)

    provider = relationship("User", foreign_keys=[provider_id])
    supporting_providers = relationship(
        "User",
        secondary="appointment_supporting_providers",
        backref="supporting_appointments",
    )
    notes = relationship("VisitNote", back_populates="appointment", order_by="VisitNote.created_at")
    audit_logs = relationship(
        "AuditLog",
        back_populates="appointment",
        order_by="AuditLog.created_at, AuditLog.id",
    )


class AppointmentSupportingProvider(Base):
    __tablename__ = "appointment_supporting_providers"

    appointment_id = Column(Integer, ForeignKey("appointments.id", ondelete="CASCADE"), primary_key=True)
    provider_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)


class VisitNote(Base):
    __tablename__ = "visit_notes"

    id = Column(Integer, primary_key=True, index=True)
    appointment_id = Column(Integer, ForeignKey("appointments.id", ondelete="CASCADE"), nullable=False)
    author_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    content = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    appointment = relationship("Appointment", back_populates="notes")
    author = relationship("User")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    appointment_id = Column(Integer, ForeignKey("appointments.id", ondelete="CASCADE"), nullable=False, index=True)
    actor_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    event_type = Column(String(50), nullable=False)
    old_value = Column(String(100), nullable=True)
    new_value = Column(String(100), nullable=True)
    details = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow)

    appointment = relationship("Appointment", back_populates="audit_logs")
    actor = relationship("User")


class WaitlistEntry(Base):
    __tablename__ = "waitlist_entries"

    id = Column(Integer, primary_key=True, index=True)
    patient_name = Column(String(150), nullable=False)
    patient_contact = Column(String(100), nullable=True)
    preferred_date = Column(Date, nullable=False, index=True)
    provider_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    visit_type = Column(String(60), nullable=False, default="Initial Consultation")
    notes = Column(Text, nullable=True)
    status = Column(String(20), nullable=False, default="waiting", index=True)
    # Valid statuses: waiting, fulfilled, removed
    fulfilled_appointment_id = Column(Integer, ForeignKey("appointments.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow)

    provider = relationship("User", foreign_keys=[provider_id])
    fulfilled_appointment = relationship("Appointment", foreign_keys=[fulfilled_appointment_id])