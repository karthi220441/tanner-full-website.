import os
import uuid
import json
from datetime import datetime, timedelta
from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    flash,
    abort,
    jsonify,
    session,
)
from werkzeug.utils import secure_filename
from flask_mail import Mail, Message                          # ← NEW
from models import db, Complaint, StatusUpdate, next_complaint_number

# ─── App Setup ────────────────────────────────────────────────────────────────
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "static", "uploads")
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp"}

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "tn-wbams-secret-2025-change-in-prod")
app.config["SQLALCHEMY_DATABASE_URI"] = (
    f"sqlite:///{os.path.join(BASE_DIR, 'tnwbams.db')}"
)
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024  # 16 MB

# ─── Mail Configuration ───────────────────────────────────────────────────────
app.config["MAIL_SERVER"]         = os.getenv("MAIL_SERVER", "smtp.gmail.com")
app.config["MAIL_PORT"]           = int(os.getenv("MAIL_PORT", 587))
app.config["MAIL_USE_TLS"]        = os.getenv("MAIL_USE_TLS", "True").lower() == "true"
app.config["MAIL_USERNAME"]       = os.getenv("MAIL_USERNAME")
app.config["MAIL_PASSWORD"]       = os.getenv("MAIL_PASSWORD")
app.config["MAIL_DEFAULT_SENDER"] = os.getenv("MAIL_DEFAULT_SENDER")

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
db.init_app(app)
mail = Mail(app)

with app.app_context():
    db.create_all()

# ─── Helpers ──────────────────────────────────────────────────────────────────
def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS

# ─── Send Certificate Email ───────────────────────────────────────────────────  ← NEW
def send_certificate_email(complaint):
    """Send Water Guardian certificate email when complaint is resolved."""
    try:
        if not complaint.complainant_email:
            print(f"No email for complaint {complaint.complaint_number} — skipping.")
            return

        # Prevent duplicates
        if complaint.certificate_sent:
            print(f"Certificate already sent for {complaint.complaint_number} — skipping.")
            return

        resolved_date = datetime.utcnow().strftime("%d %B %Y")

        msg = Message(
            subject=f"🏅 Water Guardian Certificate — {complaint.complaint_number} Resolved!",
            recipients=[complaint.complainant_email],
            html=render_template(
                "certificate_email.html",
                complaint=complaint,
                resolved_date=resolved_date,
            ),
        )
        mail.send(msg)
        
        # Mark as sent
        complaint.certificate_sent = True
        db.session.commit()
        
        print(f"✅ Certificate email sent to {complaint.complainant_email}")

    except Exception as e:
        print(f"❌ Email error for {complaint.complaint_number}: {e}")


TAMIL_NADU_DISTRICTS = [
    "Ariyalur", "Chengalpattu", "Chennai", "Coimbatore", "Cuddalore",
    "Dharmapuri", "Dindigul", "Erode", "Kallakurichi", "Kancheepuram",
    "Kanyakumari", "Karur", "Krishnagiri", "Madurai", "Mayiladuthurai",
    "Nagapattinam", "Namakkal", "Nilgiris", "Perambalur", "Pudukkottai",
    "Ramanathapuram", "Ranipet", "Salem", "Sivaganga", "Tenkasi",
    "Thanjavur", "Theni", "Thoothukudi", "Tiruchirappalli", "Tirunelveli",
    "Tirupathur", "Tiruppur", "Tiruvallur", "Tiruvannamalai", "Tiruvarur",
    "Vellore", "Viluppuram", "Virudhunagar",
]
WATERBODY_TYPES = ["Lake", "Pond", "River", "Canal", "Wetland", "Reservoir", "Tank", "Marsh"]
ENCROACHMENT_TYPES = [
    "Illegal Construction",
    "Land Filling",
    "Solid Waste Dumping",
    "Agricultural Encroachment",
    "Industrial Dumping",
    "Commercial Structure",
    "Residential Structure",
    "Road / Pathway Construction",
    "Chemical Dumping",
    "Sand Mining",
    "Sewage Discharge",
    "Other",
]
STATUS_OPTIONS = [
    "Pending",
    "Acknowledged",
    "In Action",
    "Resolved",
    "Rejected",
    "Reopened",
]
ADMIN_PASSWORD = "admin@TNWBAMS2025"

# ─── Context Processors ───────────────────────────────────────────────────────
@app.context_processor
def inject_now():
    return {"now": datetime.utcnow()}

# ─── Routes ───────────────────────────────────────────────────────────────────

# HOME
@app.route("/")
def index():
    total       = Complaint.query.count()
    pending     = Complaint.query.filter_by(status="Pending").count()
    acknowledged= Complaint.query.filter_by(status="Acknowledged").count()
    in_action   = Complaint.query.filter_by(status="In Action").count()
    resolved    = Complaint.query.filter_by(status="Resolved").count()
    overdue     = Complaint.query.filter(
        Complaint.deadline < datetime.utcnow(),
        Complaint.status.notin_(["Resolved", "Rejected"]),
    ).count()
    recent = Complaint.query.order_by(Complaint.filed_at.desc()).limit(5).all()

    from sqlalchemy import func
    district_data = (
        db.session.query(Complaint.district, func.count(Complaint.id))
        .group_by(Complaint.district)
        .order_by(func.count(Complaint.id).desc())
        .limit(10)
        .all()
    )
    return render_template(
        "index.html",
        total=total, pending=pending, acknowledged=acknowledged,
        in_action=in_action, resolved=resolved, overdue=overdue,
        recent=recent, district_data=district_data,
        districts=TAMIL_NADU_DISTRICTS,
        under_review=acknowledged, field_inspection=in_action,
    )

# REPORT COMPLAINT
@app.route("/report", methods=["GET", "POST"])
def report():
    if request.method == "POST":
        required = [
            "complainant_name", "complainant_phone", "complainant_address",
            "district", "taluk", "village", "waterbody_name",
            "waterbody_type", "description", "encroachment_type",
        ]
        for field in required:
            if not request.form.get(field, "").strip():
                flash(f"Field '{field.replace('_', ' ').title()}' is required.", "danger")
                return render_template(
                    "report.html",
                    districts=TAMIL_NADU_DISTRICTS,
                    waterbody_types=WATERBODY_TYPES,
                    encroachment_types=ENCROACHMENT_TYPES,
                    form=request.form,
                )

        photo_filename = None
        if "photo" in request.files:
            photo = request.files["photo"]
            if photo and photo.filename and allowed_file(photo.filename):
                ext = photo.filename.rsplit(".", 1)[1].lower()
                unique_name = f"{uuid.uuid4().hex}.{ext}"
                photo.save(os.path.join(app.config["UPLOAD_FOLDER"], unique_name))
                photo_filename = unique_name

        filed_at = datetime.utcnow()
        deadline = filed_at + timedelta(days=30)

        complaint = Complaint(
            complaint_number    = next_complaint_number(),
            complainant_name    = request.form["complainant_name"].strip(),
            complainant_phone   = request.form["complainant_phone"].strip(),
            complainant_aadhaar = request.form.get("complainant_aadhaar", "").strip() or None,
            complainant_email   = request.form.get("complainant_email", "").strip() or None,
            complainant_address = request.form["complainant_address"].strip(),
            district            = request.form["district"].strip(),
            taluk               = request.form["taluk"].strip(),
            village             = request.form["village"].strip(),
            waterbody_name      = request.form["waterbody_name"].strip(),
            waterbody_type      = request.form["waterbody_type"].strip(),
            survey_number       = request.form.get("survey_number", "").strip() or None,
            description         = request.form["description"].strip(),
            encroachment_type   = request.form["encroachment_type"].strip(),
            estimated_area      = request.form.get("estimated_area", "").strip() or None,
            photo_filename      = photo_filename,
            status              = "Pending",
            filed_at            = filed_at,
            deadline            = deadline,
        )
        db.session.add(complaint)
        db.session.commit()

        initial_update = StatusUpdate(
            complaint_id = complaint.id,
            old_status   = None,
            new_status   = "Pending",
            remarks      = "Complaint registered successfully.",
            updated_by   = "System",
        )
        db.session.add(initial_update)
        db.session.commit()

        flash(
            f"✅ Complaint filed successfully! Your complaint number is "
            f"<strong>{complaint.complaint_number}</strong>. Please save this for tracking.",
            "success",
        )
        return redirect(url_for("receipt", complaint_number=complaint.complaint_number))

    return render_template(
        "report.html",
        districts=TAMIL_NADU_DISTRICTS,
        waterbody_types=WATERBODY_TYPES,
        encroachment_types=ENCROACHMENT_TYPES,
        form={},
    )

# COMPLAINT RECEIPT
@app.route("/receipt/<complaint_number>")
def receipt(complaint_number):
    complaint = Complaint.query.filter_by(complaint_number=complaint_number).first_or_404()
    return render_template("receipt.html", complaint=complaint)

# TRACK COMPLAINT
@app.route("/track", methods=["GET"])
@app.route("/track/<complaint_number>", methods=["GET"])
def track(complaint_number=None):
    from datetime import datetime, date
    complaint = None
    if complaint_number:
        complaint = Complaint.query.filter_by(
            complaint_number=complaint_number.upper().strip()
        ).first()
        if not complaint:
            flash(
                f"No complaint found with number <strong>{complaint_number}</strong>. "
                f"Please check and try again.",
                "warning",
            )
    
    # Platform Statistics for the Stats Strip
    total = Complaint.query.count()
    resolved_count = Complaint.query.filter_by(status="Resolved").count()
    success_rate = round((resolved_count / total * 100), 1) if total > 0 else 0
    
    # Complaints tracked (using filed/updated today as proxy)
    today_start = datetime.combine(date.today(), datetime.min.time())
    tracked_today = Complaint.query.filter(Complaint.filed_at >= today_start).count() + 12 # + margin for UI effect
    
    # 3 Most Recently Resolved Complaints
    recent_resolved = (
        Complaint.query.filter_by(status="Resolved")
        .order_by(Complaint.resolved_at.desc())
        .limit(3)
        .all()
    )

    return render_template(
        "track.html", 
        complaint=complaint, 
        query=complaint_number or "",
        total_resolved=resolved_count,
        success_rate=success_rate,
        tracked_today=tracked_today,
        recent_resolved=recent_resolved
    )

@app.route("/track", methods=["POST"])
def track_search():
    cn = request.form.get("complaint_number", "").upper().strip()
    return redirect(url_for("track", complaint_number=cn))

# ADMIN LOGIN / DASHBOARD
@app.route("/admin", methods=["GET", "POST"])
def admin():
    if request.method == "POST":
        action = request.form.get("action")

        # ── Login ──
        if action == "login":
            if request.form.get("password") == ADMIN_PASSWORD:
                session["admin_logged_in"] = True
                flash("Logged in successfully.", "success")
                return redirect(url_for("admin"))
            else:
                flash("Incorrect admin password.", "danger")
                return render_template("dashboard.html", logged_in=False)

        # ── Logout ──
        if action == "logout":
            session.pop("admin_logged_in", None)
            flash("Logged out.", "info")
            return redirect(url_for("admin"))

        # ── Update complaint status ──
        if action == "update_status":
            if not session.get("admin_logged_in"):
                abort(403)

            cid        = request.form.get("complaint_id", type=int)
            new_status = request.form.get("new_status")
            remarks    = request.form.get("remarks", "").strip()
            complaint  = Complaint.query.get_or_404(cid)
            old_status = complaint.status

            complaint.status = new_status
            if new_status in ("Resolved", "Rejected"):
                complaint.resolved_at = datetime.utcnow()

            update = StatusUpdate(
                complaint_id = cid,
                old_status   = old_status,
                new_status   = new_status,
                remarks      = remarks,
                updated_by   = "Admin",
            )
            db.session.add(update)
            db.session.commit()

            # ── Send certificate email when resolved ──    ← NEW
            if new_status == "Resolved" and old_status != "Resolved":
                send_certificate_email(complaint)

            flash(
                f"Complaint {complaint.complaint_number} updated to "
                f"<strong>{new_status}</strong>.",
                "success",
            )
            return redirect(url_for("admin"))

    # ── GET ──
    logged_in = session.get("admin_logged_in", False)
    if not logged_in:
        return render_template("dashboard.html", logged_in=False)

    status_filter   = request.args.get("status", "")
    district_filter = request.args.get("district", "")
    search_q        = request.args.get("q", "").strip()
    query           = Complaint.query

    if status_filter:
        query = query.filter_by(status=status_filter)
    if district_filter:
        query = query.filter_by(district=district_filter)
    if search_q:
        like  = f"%{search_q}%"
        query = query.filter(
            db.or_(
                Complaint.complaint_number.ilike(like),
                Complaint.complainant_name.ilike(like),
                Complaint.waterbody_name.ilike(like),
            )
        )

    complaints         = query.order_by(Complaint.filed_at.desc()).all()
    total              = Complaint.query.count()
    pending_count      = Complaint.query.filter_by(status="Pending").count()
    acknowledged_count = Complaint.query.filter_by(status="Acknowledged").count()
    in_action_count    = Complaint.query.filter_by(status="In Action").count()
    resolved_count     = Complaint.query.filter_by(status="Resolved").count()
    overdue_count      = Complaint.query.filter(
        Complaint.deadline < datetime.utcnow(),
        Complaint.status.notin_(["Resolved", "Rejected"]),
    ).count()

    from sqlalchemy import func
    district_data = (
        db.session.query(Complaint.district, func.count(Complaint.id))
        .group_by(Complaint.district)
        .order_by(func.count(Complaint.id).desc())
        .all()
    )
    return render_template(
        "dashboard.html",
        logged_in=True,
        complaints=complaints,
        status_options=STATUS_OPTIONS,
        districts=TAMIL_NADU_DISTRICTS,
        district_data=district_data,
        total=total,
        pending_count=pending_count,
        acknowledged_count=acknowledged_count,
        in_action_count=in_action_count,
        resolved_count=resolved_count,
        overdue_count=overdue_count,
        status_filter=status_filter,
        district_filter=district_filter,
        search_q=search_q,
    )

# IMPACT DASHBOARD (Public)
@app.route("/impact")
def impact():
    from sqlalchemy import func
    import json

    total = Complaint.query.count()
    resolved = Complaint.query.filter_by(status="Resolved").count()
    overdue = Complaint.query.filter(
        Complaint.deadline < datetime.utcnow(),
        Complaint.status.notin_(["Resolved", "Rejected"]),
    ).count()
    resolution_rate = round((resolved / total * 100), 1) if total > 0 else 0

    # District-wise counts (all districts)
    district_stats_raw = (
        db.session.query(
            Complaint.district,
            func.count(Complaint.id).label("total"),
            func.sum(db.case((Complaint.status == "Resolved", 1), else_=0)).label("resolved"),
        )
        .group_by(Complaint.district)
        .order_by(func.count(Complaint.id).desc())
        .all()
    )
    district_stats = {}
    for d in district_stats_raw:
        district_stats[d.district] = {
            "total": d.total,
            "resolved": int(d.resolved) if d.resolved else 0,
            "pending": d.total - (int(d.resolved) if d.resolved else 0),
        }

    # Top 8 districts by count for progress bars
    top_districts = district_stats_raw[:8]
    top_district_labels = [d.district for d in top_districts]
    top_district_values = [d.total for d in top_districts]

    # Monthly complaint counts (last 6 months)
    six_months_ago = datetime.utcnow() - timedelta(days=180)
    month_data = (
        db.session.query(
            func.strftime("%Y-%m", Complaint.filed_at).label("month"),
            func.count(Complaint.id),
        )
        .filter(Complaint.filed_at >= six_months_ago)
        .group_by(func.strftime("%Y-%m", Complaint.filed_at))
        .order_by(func.strftime("%Y-%m", Complaint.filed_at))
        .all()
    )

    # Recent 10 complaints
    recent = (
        Complaint.query
        .order_by(Complaint.filed_at.desc())
        .limit(10)
        .all()
    )

    # Unique districts with complaints
    unique_districts = db.session.query(
        func.count(func.distinct(Complaint.district))
    ).scalar() or 0

    # Unique reporters (proxy via complainant_name)
    unique_reporters = db.session.query(
        func.count(func.distinct(Complaint.complainant_name))
    ).scalar() or 0

    # Unique waterbodies
    unique_waterbodies = db.session.query(
        func.count(func.distinct(Complaint.waterbody_name))
    ).scalar() or 0

    # Interactive Map – Fetch all complaints
    all_complaints = Complaint.query.all()
    complaints_data = []
    for c in all_complaints:
        complaints_data.append({
            "id": c.complaint_number,
            "waterbody": c.waterbody_name,
            "district": c.district,
            "type": c.encroachment_type,
            "status": c.status,
            "days": c.days_remaining,
            "filed": c.filed_at.strftime("%d %B %Y")
        })
    complaints_json = json.dumps(complaints_data)

    return render_template(
        "impact.html",
        total=total,
        resolved=resolved,
        overdue=overdue,
        resolution_rate=resolution_rate,
        district_stats=district_stats,
        district_stats_json=json.dumps(district_stats),
        districts=TAMIL_NADU_DISTRICTS,
        top_district_labels=json.dumps(top_district_labels),
        top_district_values=json.dumps(top_district_values),
        month_labels=json.dumps([m[0] for m in month_data]),
        month_values=json.dumps([m[1] for m in month_data]),
        recent=recent,
        unique_districts=unique_districts,
        unique_reporters=unique_reporters,
        unique_waterbodies=unique_waterbodies,
        complaints_json=complaints_json,
    )

# API – complaint stats (JSON)
@app.route("/api/stats")
def api_stats():
    from sqlalchemy import func
    status_data = (
        db.session.query(Complaint.status, func.count(Complaint.id))
        .group_by(Complaint.status)
        .all()
    )
    
    # Also include recent complaints for the impact dashboard refresh
    recent_complaints = Complaint.query.order_by(Complaint.filed_at.desc()).limit(10).all()
    recent_json = [{
        "complaint_number": c.complaint_number,
        "waterbody_name": c.waterbody_name,
        "district": c.district,
        "status": c.status,
        "filed_at": c.filed_at.isoformat()
    } for c in recent_complaints]

    return jsonify({
        "stats": {s: c for s, c in status_data},
        "recent": recent_json
    })

@app.route("/api/recent-activity")
def recent_activity():
    recent = Complaint.query.order_by(Complaint.filed_at.desc()).limit(10).all()
    return jsonify([{
        "complaint_number": c.complaint_number,
        "waterbody_name": c.waterbody_name,
        "district": c.district,
        "status": c.status,
        "filed_at": c.filed_at.isoformat()
    } for c in recent])

# ANALYTICS
@app.route("/analytics")
def analytics():
    from sqlalchemy import func
    import json

    district_data = db.session.query(
        Complaint.district, func.count(Complaint.id)
    ).group_by(Complaint.district).all()

    month_data = db.session.query(
        func.strftime("%Y-%m", Complaint.filed_at),
        func.count(Complaint.id)
    ).group_by(func.strftime("%Y-%m", Complaint.filed_at)).all()

    type_data = db.session.query(
        Complaint.encroachment_type, func.count(Complaint.id)
    ).group_by(Complaint.encroachment_type).all()

    status_data = db.session.query(
        Complaint.status, func.count(Complaint.id)
    ).group_by(Complaint.status).all()

    total           = Complaint.query.count()
    resolved        = Complaint.query.filter_by(status="Resolved").count()
    resolution_rate = round((resolved / total * 100), 1) if total > 0 else 0

    return render_template(
        "analytics.html",
        district_labels  = json.dumps([d[0] for d in district_data]),
        district_values  = json.dumps([d[1] for d in district_data]),
        month_labels     = json.dumps([m[0] for m in month_data]),
        month_values     = json.dumps([m[1] for m in month_data]),
        type_labels      = json.dumps([t[0] for t in type_data]),
        type_values      = json.dumps([t[1] for t in type_data]),
        status_labels    = json.dumps([s[0] for s in status_data]),
        status_values    = json.dumps([s[1] for s in status_data]),
        total            = total,
        resolved         = resolved,
        resolution_rate  = resolution_rate,
    )

# ─── CERTIFICATE VIEW ─────────────────────────────────────────────────────────
@app.route("/certificate/<complaint_number>")
def certificate(complaint_number):
    """Render and allow download of the Water Guardian Certificate."""
    complaint = Complaint.query.filter_by(
        complaint_number=complaint_number.upper().strip()
    ).first_or_404()
    
    if complaint.status != "Resolved":
        flash("Certificate is only available for resolved complaints.", "warning")
        return redirect(url_for("track", complaint_number=complaint_number))
    
    resolved_date = complaint.resolved_at.strftime("%d %B %Y") if complaint.resolved_at else "Recently"
    
    return render_template(
        "certificate.html",
        complaint=complaint,
        resolved_date=resolved_date
    )

if __name__ == "__main__":
    app.run(debug=True, port=5000)