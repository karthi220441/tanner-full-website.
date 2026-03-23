from datetime import datetime, timedelta
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


class Complaint(db.Model):
    __tablename__ = "complaints"

    id               = db.Column(db.Integer, primary_key=True)
    complaint_number = db.Column(db.String(20), unique=True, nullable=False)

    # ── Complainant Details ───────────────────────────────────────────────────
    complainant_name    = db.Column(db.String(120), nullable=False)
    complainant_phone   = db.Column(db.String(15),  nullable=False)
    complainant_aadhaar = db.Column(db.String(20),  nullable=True)   # XXXX-XXXX-XXXX
    complainant_email   = db.Column(db.String(120), nullable=True)   # ✅ already exists
    complainant_address = db.Column(db.Text,        nullable=False)

    # ── Waterbody / Encroachment Details ─────────────────────────────────────
    district         = db.Column(db.String(80),  nullable=False)
    taluk            = db.Column(db.String(80),  nullable=False)
    village          = db.Column(db.String(80),  nullable=False)
    waterbody_name   = db.Column(db.String(120), nullable=False)
    waterbody_type   = db.Column(db.String(60),  nullable=False)
    survey_number    = db.Column(db.String(60),  nullable=True)
    description      = db.Column(db.Text,        nullable=False)
    encroachment_type= db.Column(db.String(80),  nullable=False)
    estimated_area   = db.Column(db.String(40),  nullable=True)

    # ── Evidence ─────────────────────────────────────────────────────────────
    photo_filename = db.Column(db.String(256), nullable=True)

    # ── Lifecycle ─────────────────────────────────────────────────────────────
    status      = db.Column(db.String(30),  nullable=False, default="Pending")
    filed_at    = db.Column(db.DateTime,    nullable=False, default=datetime.utcnow)
    deadline    = db.Column(db.DateTime,    nullable=False)   # filed_at + 30 days
    resolved_at = db.Column(db.DateTime,    nullable=True)

    # ── NEW: Certificate tracking ─────────────────────────────────────────────
    certificate_sent = db.Column(db.Boolean, default=False, nullable=False)  # ← NEW
    # Tracks whether the Water Guardian certificate email has been sent

    # ── Relationships ─────────────────────────────────────────────────────────
    updates = db.relationship(
        "StatusUpdate",
        backref="complaint",
        lazy=True,
        cascade="all, delete-orphan",
    )

    def __repr__(self):
        return f"<Complaint {self.complaint_number}>"

    # ── Properties ────────────────────────────────────────────────────────────
    @property
    def days_remaining(self):
        """Days left until the 30-day resolution deadline (negative = overdue)."""
        delta = self.deadline - datetime.utcnow()
        return delta.days

    @property
    def is_overdue(self):
        return datetime.utcnow() > self.deadline and self.status not in (
            "Resolved",
            "Rejected",
        )

    @property
    def progress_percent(self):
        """Returns 0-100 based on status for progress bar."""
        mapping = {
            "Pending":      25,
            "Acknowledged": 50,
            "In Action":    75,
            "Resolved":     100,
            "Rejected":     100,
            "Reopened":     25,
        }
        return mapping.get(self.status, 25)

    @property
    def status_color(self):                                        # ← NEW
        """Returns Bootstrap/CSS color class for status badge."""
        mapping = {
            "Pending":      "danger",
            "Acknowledged": "warning",
            "In Action":    "primary",
            "Resolved":     "success",
            "Rejected":     "secondary",
            "Reopened":     "info",
        }
        return mapping.get(self.status, "secondary")

    @property
    def days_taken(self):                                          # ← NEW
        """Days taken to resolve — used in certificate email."""
        if self.resolved_at:
            return (self.resolved_at - self.filed_at).days
        return (datetime.utcnow() - self.filed_at).days

    @property
    def has_email(self):                                           # ← NEW
        """Quick check if complainant provided email."""
        return bool(self.complainant_email and self.complainant_email.strip())


class StatusUpdate(db.Model):
    __tablename__ = "status_updates"

    id           = db.Column(db.Integer, primary_key=True)
    complaint_id = db.Column(
        db.Integer, db.ForeignKey("complaints.id"), nullable=False
    )
    updated_by  = db.Column(db.String(80), default="Admin",        nullable=False)
    old_status  = db.Column(db.String(30),                          nullable=True)
    new_status  = db.Column(db.String(30),                          nullable=False)
    remarks     = db.Column(db.Text,                                nullable=True)
    updated_at  = db.Column(db.DateTime,  default=datetime.utcnow, nullable=False)

    def __repr__(self):
        return f"<StatusUpdate {self.id} → {self.new_status}>"


# ─── Helpers ──────────────────────────────────────────────────────────────────
def generate_complaint_number(year: int, sequence: int) -> str:
    """Generate complaint number in the format TN-WB-YYYY-NNNN."""
    return f"TN-WB-{year}-{sequence:04d}"


def next_complaint_number() -> str:
    year   = datetime.utcnow().year
    prefix = f"TN-WB-{year}-"
    last   = (
        Complaint.query
        .filter(Complaint.complaint_number.like(f"{prefix}%"))
        .order_by(Complaint.complaint_number.desc())
        .first()
    )
    if last:
        seq = int(last.complaint_number.split("-")[-1]) + 1
    else:
        seq = 1
    return generate_complaint_number(year, seq)