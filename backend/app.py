from flask import Flask, request, jsonify, send_file, session, render_template, redirect, url_for
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime, date, time, timedelta, timezone
from extensions import db
import os
import requests
import secrets
import io
import qrcode
from sqlalchemy.exc import IntegrityError
from dotenv import load_dotenv


load_dotenv()

app = Flask(__name__)

app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv("DATABASE_URL")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY")

db.init_app(app)

from models.student import Student
from models.attendance import Attendance
from models.term import Term
ATTENDANCE_CUTOFF = time(9, 30)
KENYA_TIMEZONE = timezone(timedelta(hours=3))
from models.sms_notification import SMSNotification
from models.guardian import Guardian
from models.qr_code import StudentQRCode
from models.user import User

def validate_date(date_string):
   try:
      date = datetime.strptime(date_string, "%Y-%m-%d").date()

      if date > datetime.today().date():
         return None

      return date

   except ValueError:
      return None

def validate_name(name):
   if not name or not name.strip():
      return False

   return True

def validate_admission_number(admission_number):
   if not admission_number or not admission_number.strip():
      return False

   return True

def validate_grade(grade):
   valid_grades = [
      "PP 1",
      "PP 2",
      "PP 3",
      "Grade 1",
      "Grade 2",
      "Grade 3",
      "Grade 4",
      "Grade 5",
      "Grade 6",
      "Grade 7"
   ]

   if grade.strip() not in valid_grades:
      return False

   return True


def validate_student_data(data):
   if not validate_name(data["first_name"]):
      return "First name cannot be empty"

   if not validate_name(data["last_name"]):
      return "Last name cannot be empty"

   if not validate_admission_number(data["admission_number"]):
      return "Admission number cannot be empty"

   if not validate_grade(data["grade"]):
      return "Invalid grade"

   if data.get("date_of_birth"):
      date_of_birth = validate_date(data["date_of_birth"])

      if date_of_birth is None:
         return "Invalid date of birth. Use YYYY-MM-DD format."

   return None


@app.route("/")
def home():
  return "Karibu Salama Gate!"


@app.route("/dashboard")
def dashboard():
   if "user_id" not in session:
      return redirect(url_for("login"))

   now = datetime.now(KENYA_TIMEZONE)
   today = now.date()

   recent_arrivals = db.session.query(
      Attendance,
      Student
   ).join(
      Student,
      Attendance.student_id == Student.id
   ).order_by(
      Attendance.attendance_date.desc(),
      Attendance.arrival_time.desc()
   ).limit(10).all()

   recent_departures = db.session.query(
      Attendance,
      Student
   ).join(
      Student,
      Attendance.student_id == Student.id
   ).filter(
      Attendance.departure_time.isnot(None)
   ).order_by(
      Attendance.departure_time.desc()
   ).limit(10).all()

   recent_activities = []

   for attendance, student in recent_arrivals:
      recent_activities.append({
         "student_name": f"{student.first_name} {student.last_name}",
         "admission_number": student.admission_number,
         "activity_type": "Arrival",
         "activity_time": attendance.arrival_time
      })

   for attendance, student in recent_departures:
      recent_activities.append({
         "student_name": f"{student.first_name} {student.last_name}",
         "admission_number": student.admission_number,
         "activity_type": "Departure",
         "activity_time": attendance.departure_time
      })

   recent_activities.sort(
      key=lambda activity: activity["activity_time"],
      reverse=True
   )

   recent_activities = recent_activities[:10]

   total_students = Student.query.count()

   present_today = Attendance.query.filter_by(
      attendance_date=today
   ).with_entities(Attendance.student_id).distinct().count()

   not_arrived = total_students - present_today

   if now.time() >= ATTENDANCE_CUTOFF:
      absent_today = not_arrived
      yet_to_arrive = 0
   else:
      absent_today = 0
      yet_to_arrive = not_arrived
   
   return render_template(
      "dashboard.html",
      total_students=total_students,
      present_today=present_today,
      absent_today=absent_today,
      yet_to_arrive=yet_to_arrive,
      recent_activities=recent_activities
      )

@app.route("/school-terms")
def school_terms():
   if "user_id" not in session:
      return redirect(url_for("login"))

   terms = Term.query.order_by(Term.start_date.desc()).all()

   return render_template(
      "school_terms.html",
      terms=terms
   )

@app.route("/school-terms/add", methods=["POST"])
def add_school_term():
   if "user_id" not in session:
      return jsonify({"error": "Please log in first"}), 401

   if session.get("user_role") != "ADMIN":
      return jsonify({"error": "Access denied"}), 403

   data = request.get_json()

   if not isinstance(data, dict):
      return jsonify({"error": "Invalid request data"}), 400

   name = data.get("name")
   start_date = data.get("start_date")
   end_date = data.get("end_date")

   if not name or not start_date or not end_date:
      return jsonify({"error": "All fields are required"}), 400
   
   try:
      start_date = date.fromisoformat(start_date)
      end_date = date.fromisoformat(end_date)
   except (ValueError, TypeError):
      return jsonify({"error": "Invalid date format. Use YYYY-MM-DD"}), 400
   
   if end_date < start_date:
      return jsonify({"error": "End date cannot be before start date"}), 400

   new_term = Term(
      name=name,
      start_date=start_date,
      end_date=end_date,
      is_active=False
   )

   db.session.add(new_term)
   db.session.commit()

   return jsonify({
      "message": "School term created successfully",
      "term_id": new_term.id,
      "name": new_term.name
   }), 201


@app.route("/logout")
def logout():
   session.clear()
   return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
   if request.method == "GET":
      return render_template("login.html")
   
   email = request.form.get("email")
   password = request.form.get("password")

   user = User.query.filter_by(email=email).first()

   if not user or not user.is_active or not check_password_hash(user.password_hash, password):
      return "Invalid email or password", 401

   session["user_id"] = user.id
   session["user_role"] = user.role

   return redirect(url_for("dashboard"))

  



@app.route("/students", methods=["POST"])
def create_student():
   data = request.get_json()

   if not data:
      return jsonify({
         "message": "Request body is required"
      }), 400

   required_fields = ["admission_number", "first_name", "last_name", "grade"]

   for field in required_fields:
      if field not in data or not data[field]:
         return jsonify({
            "message": f"{field} is required"
         }), 400

   error = validate_student_data(data)

   if error:
      return jsonify({
         "message": error
      }), 400

   date_of_birth = validate_date(data["date_of_birth"]) if data.get("date_of_birth") else None

   admission_number = data["admission_number"].strip()

   existing_student = Student.query.filter_by(
      admission_number=admission_number
   ).first()

   if existing_student:
      return jsonify({
         "message": "Admission number already exists"
      }), 409

   student = Student(
        admission_number=admission_number,
        first_name=data["first_name"].strip(),
        last_name=data["last_name"].strip(),
        grade=data["grade"].strip(),
        date_of_birth=date_of_birth,
        parent_name=data.get("parent_name"),
        parent_phone=data.get("parent_phone")
     )
   
   
   qr_token = secrets.token_urlsafe(32)

   db.session.add(student)
   db.session.flush()

   qr_code = StudentQRCode(
      student_id=student.id,
      token=qr_token
   )

   db.session.add(qr_code)
   db.session.commit()

   return jsonify({
      "message": "Student created successfully",
      "student": {
         "id": student.id,
         "admission_number": student.admission_number,
         "first_name": student.first_name,
         "last_name": student.last_name,
         "grade": student.grade,
         "qr_code": {
            "id": qr_code.id,
            "is_active": qr_code.is_active,
            "created_at": qr_code.created_at.isoformat()
         },
         "date_of_birth": student.date_of_birth.isoformat() if student.date_of_birth else None,
         "parent_name": student.parent_name,
         "parent_phone": student.parent_phone
      }
   }), 201

@app.route("/students/<int:student_id>/qr-code", methods=["GET"])
def download_student_qr_code(student_id):

   student = db.session.get(Student, student_id)

   if student is None:
      return jsonify({
         "message": "Student not found"
      }), 404

   qr_code = StudentQRCode.query.filter_by(
      student_id=student.id,
      is_active=True
   ).first()

   if qr_code is None:
      return jsonify({
         "message": "No active QR code found for this student"
      }), 404

   qr_image = qrcode.make(qr_code.token)

   image_buffer = io.BytesIO()
   qr_image.save(image_buffer, format="PNG")
   image_buffer.seek(0)

   return send_file(
      image_buffer,
      mimetype="image/png",
      as_attachment=True,
      download_name=f"{student.admission_number}_QR.png"
   )


@app.route("/students", methods=["GET"])
def get_students():
   students = Student.query.all()

   return jsonify([
      {
         "id": student.id,
         "admission_number": student.admission_number,
         "first_name": student.first_name,
         "last_name": student.last_name,
         "grade": student.grade,
         "date_of_birth": student.date_of_birth.isoformat() if student.date_of_birth else None
      }
      for student in students
   ])

@app.route("/students/search", methods=["GET"])
def search_student():
   admission_number = request.args.get("admission_number")

   if not admission_number:
      return jsonify({
         "message": "Admission number required!"
      }), 400

   student = Student.query.filter_by(
      admission_number=admission_number
   ).first()

   if student is None:
      return jsonify({
         "message": "Student not found!"
      }), 404

   return jsonify({
      "id": student.id,
      "admission_number": student.admission_number,
      "first_name": student.first_name,
      "last_name": student.last_name,
      "grade": student.grade,
      "date_of_birth": student.date_of_birth.isoformat() if student.date_of_birth else None
   })

@app.route("/students/<int:id>", methods=["GET"])
def get_student(id):
   student = Student.query.get(id)

   if student is None:
      return jsonify({
         "message": "Student not found!"
      }), 404

   return jsonify({
      "id": student.id,
      "admission_number": student.admission_number,
      "first_name": student.first_name,
      "last_name": student.last_name,
      "grade": student.grade,
      "date_of_birth": student.date_of_birth.isoformat() if student.date_of_birth else None
   })


@app.route("/students/<int:id>", methods=["PUT"])
def update_student(id):
   student = Student.query.get(id)

   if student is None:
      return jsonify({
         "message": "Student not found!"
      }), 404

   data = request.get_json()

   if not data:
      return jsonify({
         "message": "Request body is required"
      }), 400

   required_fields = ["admission_number", "first_name", "last_name", "grade"]

   for field in required_fields:
      if field not in data or not data[field]:
         return jsonify({
            "message": f"{field} is required"
         }), 400

   error = validate_student_data(data)

   if error:
      return jsonify({
         "message": error
      }), 400

   date_of_birth = validate_date(data["date_of_birth"]) if data.get("date_of_birth") else None

   admission_number = data["admission_number"].strip()

   existing_student = Student.query.filter_by(
      admission_number=admission_number
   ).first()

   if existing_student and existing_student.id != student.id:
      return jsonify({
         "message": "Admission number already exists"
      }), 409

   student.admission_number = admission_number
   student.first_name = data["first_name"].strip()
   student.last_name = data["last_name"].strip()
   student.grade = data["grade"].strip()
   student.date_of_birth = date_of_birth

   db.session.commit()

   return jsonify({
      "message": "Student updated successfully!",
      "student": {
         "id": student.id,
         "admission_number": student.admission_number,
         "first_name": student.first_name,
         "last_name": student.last_name,
         "grade": student.grade,
         "qr_code": {
            "id": qr_code.id,
            "is_active": qr_code.is_active,
            "created_at": qr_code.created_at.isoformat()
         },
         "date_of_birth": student.date_of_birth.isoformat() if student.date_of_birth else None
      }
   })

@app.route("/students/<int:id>", methods=["DELETE"])
def delete_student(id):
   student = Student.query.get(id)

   if student is None:
      return jsonify({
         "message": "Student not found!"
      }), 404

   db.session.delete(student)
   db.session.commit()

   return jsonify({
      "message": "Student deleted successfully!"
   })


def notify_student_guardians(student, attendance, notification_type, event_time):
   guardians = Guardian.query.filter_by(
      student_id=student.id,
      is_active=True,
      sms_enabled=True
   ).all()

   sms_sent = False

   for guardian in guardians:
      if not guardian.phone:
         continue

      if notification_type == "ARRIVAL":
         sms_message = (
            f"Dear {guardian.full_name}, "
            f"your child {student.first_name} {student.last_name} "
            f"has safely arrived at school today at "
            f"{event_time.strftime('%I:%M %p')}. Thank you."
         )
      else:
         sms_message = (
            f"Dear {guardian.full_name}, "
            f"your child {student.first_name} {student.last_name} "
            f"has left school today at "
            f"{event_time.strftime('%I:%M %p')}. Thank you."
         )

      phone_number = guardian.phone.strip().replace("+", "")

      notification = SMSNotification(
         attendance_id=attendance.id,
         notification_type=notification_type,
         recipient_phone=phone_number,
         message_id=None,
         status="PENDING"
      )

      try:
         db.session.add(notification)
         db.session.commit()

      except IntegrityError:
         db.session.rollback()

         print(
            f"Duplicate SMS prevented for guardian "
            f"{guardian.id}, attendance {attendance.id}"
         )
         continue

      except Exception as error:
         db.session.rollback()

         print(
            f"Could not create SMS notification for guardian "
            f"{guardian.id}: {error}"
         )
         continue

      try:
         sent, message_id, status = send_sms(
            phone_number,
            sms_message
         )

         notification.message_id = message_id

         if status:
            notification.status = status.strip().upper()
         else:
            notification.status = "UNKNOWN"

         db.session.commit()

         if sent:
            sms_sent = True

      except Exception as error:
         notification_id = notification.id

         db.session.rollback()

         print(
            f"SMS processing failed for guardian "
            f"{guardian.id}: {error}"
         )

         existing_notification = db.session.get(
            SMSNotification,
            notification_id
         )

         if existing_notification:
            existing_notification.status = "UNKNOWN"
            db.session.commit()

   return sms_sent



@app.route("/qr/scan", methods=["POST"])
def scan_qr_code():

   data = request.get_json()

   if not data or "token" not in data:
      return jsonify({
         "message": "QR token is required"
      }), 400

   token = data["token"].strip()

   if not token:
      return jsonify({
         "message": "QR token cannot be empty"
      }), 400

   qr_code = StudentQRCode.query.filter_by(
      token=token,
      is_active=True
   ).first()

   if qr_code is None:
      return jsonify({
         "message": "Invalid or inactive QR code"
      }), 404

   student = db.session.get(Student, qr_code.student_id)

   if student is None:
      return jsonify({
         "message": "Student not found"
      }), 404

   return jsonify({
      "message": "QR code scanned successfully",
      "student": {
         "id": student.id,
         "admission_number": student.admission_number,
         "first_name": student.first_name,
         "last_name": student.last_name,
         "grade": student.grade
      }
   }), 200

@app.route("/attendance/arrival", methods=["POST"])
def record_arrival():
   data = request.get_json()

   if not data or "admission_number" not in data:
      return jsonify({
         "message": "Admission number is required"
      }), 400

   admission_number = data["admission_number"].strip()

   student = Student.query.filter_by(
      admission_number=admission_number
   ).first()

   if student is None:
      return jsonify({
         "message": "Student not found"
      }), 404

   now = datetime.now(KENYA_TIMEZONE)
   today = now.date()

   existing_attendance = Attendance.query.filter_by(
      student_id=student.id,
      attendance_date=today
   ).first()

   if existing_attendance:
      return jsonify({
         "message": "Student has already arrived today."
      }), 409

   attendance = Attendance(
      student_id=student.id,
      attendance_date=today,
      arrival_time=now.replace(tzinfo=None)
   )

   db.session.add(attendance)
   db.session.commit()

   sms_sent = notify_student_guardians(
      student,
      attendance,
      "ARRIVAL",
      attendance.arrival_time
   )

   return jsonify({
      "message": "Arrival recorded successfully",
      "sms_sent": sms_sent,
      "student": {
         "id": student.id,
         "admission_number": student.admission_number,
         "first_name": student.first_name,
         "last_name": student.last_name,
         "grade": student.grade,
         "arrival_time": attendance.arrival_time.isoformat()
      }
   }), 201


@app.route("/attendance/departure", methods=["POST"])

def record_departure():

   data = request.get_json()
   
   if not data or "admission_number" not in data:

      return jsonify({
         "message": "Admission number is required"
      }), 400

   admission_number = data["admission_number"].strip()

   student = Student.query.filter_by(
      admission_number=admission_number
   ).first()

   if student is None:

      return jsonify({
         "message": "Student not found"
      }), 404
   
   now = datetime.now(KENYA_TIMEZONE)
   today = now.date()

   attendance = Attendance.query.filter_by(
      student_id=student.id,
      attendance_date=today
   ).first()

   if attendance is None:

      return jsonify({
         "message": "Student has no arrival record for today."
      }), 404

   if attendance.departure_time is not None:

      return jsonify({
         "message": "Student has already departed today."
      }), 409

   attendance.departure_time = now.replace(tzinfo=None)
   
   db.session.commit()

   sms_sent = notify_student_guardians(
      student,
      attendance,
      "DEPARTURE",
      attendance.departure_time
   )

   return jsonify({
         "message": "Departure recorded successfully",
         "sms_sent": sms_sent,
         "student": {
            "id": student.id,
            "admission_number": student.admission_number,
            "first_name": student.first_name,
            "last_name": student.last_name,
            "grade": student.grade,
            "arrival_time": attendance.arrival_time.isoformat(),
            "departure_time": attendance.departure_time.isoformat()
         }
      }), 200

@app.route("/attendance", methods=["GET"])
def get_attendance():

   # attendance_records = Attendance.query.all()

   requested_date = request.args.get("date")

   if requested_date:
      requested_date = validate_date(requested_date)

      if requested_date is None:
         return jsonify({
            "message": "Invalid date. Use YYYY-MM-DD."
         }), 400

      attendance_records = Attendance.query.filter_by(
         attendance_date=requested_date
      ).all()

   else:
      attendance_records = Attendance.query.all()

   results  = []

   for attendance in attendance_records:

      student = Student.query.get(attendance.student_id)

      results.append({
         "id": attendance.id,
         "student_id": attendance.student_id,
         "admission_number": student.admission_number,
         "first_name": student.first_name,
         "last_name": student.last_name,
         "grade": student.grade,
         "attendance_date": attendance.attendance_date.isoformat(),
         "arrival_time": attendance.arrival_time.isoformat(),
         "departure_time": attendance.departure_time.isoformat() if attendance.departure_time else None
      })
      
   return jsonify(results), 200

@app.route("/attendance/student/<admission_number>", methods=["GET"]) 
def get_student_attendance(admission_number):

   student = Student.query.filter_by(
      admission_number=admission_number
   ).first()

   if student is None:
      return jsonify({
         "message": "Student not found"
      }), 404

   attendance_records = Attendance.query.filter_by(
      student_id=student.id
   ).all()

   results = []

   for attendance in attendance_records:

      results.append({
         "attendance_id": attendance.id,
         "attendance_date": attendance.attendance_date.isoformat(),
         "arrival_time": attendance.arrival_time.isoformat(),
         "departure_time": attendance.departure_time.isoformat() if attendance.departure_time else None
      })

   return jsonify({
      "student": {
         "id": student.id,
         "admission_number": student.admission_number,
         "first_name": student.first_name,
         "last_name": student.last_name,
         "grade": student.grade
      },
      "attendance_records": results
   }), 200


def send_sms(phone_number, message):
    environment = os.getenv("PAYGRID_ENVIRONMENT", "SANDBOX").upper()
    base_url = os.getenv("PAYGRID_BASE_URL", "").rstrip("/")

    if environment == "PRODUCTION":
        api_key = os.getenv("PAYGRID_PRODUCTION_API_KEY")
        sender_id = os.getenv("PAYGRID_PRODUCTION_SENDER_ID")
    else:
        api_key = os.getenv("PAYGRID_API_KEY")
        sender_id = "CommsGrid"

    if not api_key or not base_url or not sender_id:
        print("SMS settings are missing from .env")
        return False, None, "FAILED"

    payload = {
        "recipient": [phone_number],
        "message": message,
        "sender_id": sender_id
    }

    try:
        response = requests.post(
            f"{base_url}/sms/send",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Accept": "application/json",
                "Content-Type": "application/json"
            },
            json=payload,
            timeout=20
        )

        print("SMS environment:", environment)
        print("SMS HTTP status:", response.status_code)

        if not response.ok:
            print("SMS request rejected:", response.text)

            if response.status_code >= 500:
               return False, None, "UNKNOWN"
            
            return False, None, "FAILED"

        try:
            result = response.json()
        except ValueError:
            print("Paygrid returned an unreadable response.")
            return False, None, "UNKNOWN"

        data = result.get("data", {})

        if not isinstance(data, dict):
            print("Unexpected Paygrid response structure.")
            return False, None, "UNKNOWN"

        details = data.get("details", [])
        sms_details = details[0] if details else {}

        if not isinstance(sms_details, dict):
            print("Unexpected SMS details structure.")
            return False, None, "UNKNOWN"

        message_id = sms_details.get("message_id")
        sms_status = sms_details.get("status")

        if not message_id:
            print("Paygrid response did not include a message ID.")
            return False, None, "UNKNOWN"

        if not sms_status:
            sms_status = "QUEUED"

        if isinstance(sms_status, str):
            sms_status = sms_status.strip().upper()

        return True, message_id, sms_status

    except requests.Timeout as error:
        print("SMS request timed out; delivery is uncertain:", error)
        return False, None, "UNKNOWN"

    except requests.ConnectionError as error:
        print("SMS connection failed; delivery may be uncertain:", error)
        return False, None, "UNKNOWN"

    except requests.RequestException as error:
        print("SMS request error:", error)
        return False, None, "UNKNOWN"



with app.app_context():
    db.create_all()

@app.route("/sms-notifications", methods=["GET"])
def get_sms_notifications():
   notifications = SMSNotification.query.order_by(
      SMSNotification.created_at.desc()
   ).all()

   return jsonify({
      "count": len(notifications),
      "notifications": [
         {
            "id": notification.id,
            "attendance_id": notification.attendance_id,
            "notification_type": notification.notification_type,
            "recipient_phone": notification.recipient_phone,
            "message_id": notification.message_id,
            "status": notification.status,
            "created_at": notification.created_at.isoformat()
         }
         for notification in notifications
      ]
   }), 200


@app.route("/sms-status/<string:message_id>", methods=["GET"])
def check_sms_status(message_id):
   environment = os.getenv("PAYGRID_ENVIRONMENT", "SANDBOX").upper()
   base_url = os.getenv("PAYGRID_BASE_URL", "").rstrip("/")

   if environment == "PRODUCTION":
      api_key = os.getenv("PAYGRID_PRODUCTION_API_KEY")
   else:
      api_key = os.getenv("PAYGRID_API_KEY")

   if not api_key or not base_url:
      return jsonify({
         "error": "SMS settings are missing from .env"
      }), 500

   try:
      response = requests.get(
         f"{base_url}/sms/status/{message_id}",
         headers={
            "Authorization": f"Bearer {api_key}",
            "Accept": "application/json"
         },
         timeout=30
      )

      try:
         result = response.json()
      except ValueError:
         return jsonify({
            "error": "Paygrid returned an invalid JSON response"
         }), 502

      if not response.ok:
         return jsonify(result), response.status_code

      #update the database only if Paygrid returns a status in the expected location
      data = result.get("data", {})
     
      if isinstance(data, dict):
         sms_status = data.get("status")

         valid_statuses = {
            "QUEUED",
            "SENT",
            "DELIVERED",
            "FAILED"
         }

         if isinstance(sms_status, str):
            sms_status = sms_status.strip().upper()

            if sms_status in valid_statuses:
               notification = SMSNotification.query.filter_by(
                  message_id=message_id
               ).first()

               if notification:
                  notification.status=sms_status
                  db.session.commit()

      return jsonify(result), response.status_code

   except requests.RequestException as error:
      print("SMS status connection error:", error)
      return jsonify({
         "error": "Could not connect to Paygrid"
      }), 502
   except Exception as error:
      db.session.rollback()
      print("SMS status processing error", error)
      return jsonify({
         "error": "Could not process SMS status"
      }), 500

@app.route("/students/<int:student_id>/guardians", methods=["POST"])
def add_guardian(student_id):
   student = Student.query.get(student_id)

   if student is None:
      return jsonify({
         "message": "Student not found"
      }), 404

   data = request.get_json()

   if not data:
      return jsonify({
         "message": "Request body is required"
      }), 400
   
   required_fields = ["full_name", "phone", "relationship"]

   for field in required_fields:
      if not isinstance(data.get(field), str) or not data[field].strip():
         return jsonify({
            "message": f"{field} is required"
         }), 400

   phone = data["phone"].strip()

   if not phone.isdigit() or len(phone) < 10 or len(phone) > 15:
      return jsonify({
         "message": "Invalid phone number"
      }), 400

   guardian = Guardian(
      student_id=student.id,
      full_name=data["full_name"].strip(),
      phone=phone,
      relationship=data["relationship"].strip(),
      sms_enabled=data.get("sms_enabled", True),
      is_active=True
   )

   db.session.add(guardian)
   db.session.commit()

   return jsonify({
      "message": "Guardian added successfully",
      "guardian": {
         "id": guardian.id,
         "student_id": guardian.student_id,
         "full_name": guardian.full_name,
         "phone": guardian.phone,
         "relationship": guardian.relationship,
         "sms_enabled": guardian.sms_enabled,
         "is_active": guardian.is_active
      }
   }), 201


@app.route("/students/<int:student_id>/guardians", methods=["GET"])
def get_guardians(student_id):
   student = Student.query.get(student_id)

   if student is None:
      return jsonify({
         "message": "Student not found"
      }), 404

   guardians = Guardian.query.filter_by(
      student_id=student.id
   ).all()

   return jsonify([
      {
         "id": guardian.id,
         "student_id": guardian.student_id,
         "full_name": guardian.full_name,
         "phone": guardian.phone,
         "relationship": guardian.relationship,
         "sms_enabled": guardian.sms_enabled,
         "is_active": guardian.is_active
      }
      for guardian in guardians
   ]), 200

@app.route("/guardians/<int:guardian_id>", methods=["PUT"])
def update_guardian(guardian_id):
   guardian = Guardian.query.get(guardian_id)

   if guardian is None:
      return jsonify({
         "message": "Guardian not found"
      }), 404

   data = request.get_json()

   if not data:
      return jsonify({
         "message": "Request body is required"
      }), 400

   if "full_name" in data:
      if not isinstance(data["full_name"], str) or not data["full_name"].strip():
         return jsonify({
            "message": "full name cannot be empty"
         }), 400
      guardian.full_name = data["full_name"].strip()

   if "phone" in data:
      phone = str(data["phone"]).strip()

      if not phone.isdigit() or len(phone) < 10 or len(phone) > 15:
         return jsonify({
            "message": "Invalid phone number"
         }), 400

      guardian.phone = phone

   if "relationship" in data:
      if not isinstance(data["relationship"], str) or not data["relationship"].strip():
         return jsonify({
            "message": "Relationship cannot be empty"
         }), 400
      guardian.relationship = data["relationship"].strip()

   if "sms_enabled" in data:
      if not isinstance(data["sms_enabled"], bool):
         return jsonify({
            "message": "sms_enabled must be true or false"
         }), 400
      guardian.sms_enabled = data["sms_enabled"]

   db.session.commit()

   return jsonify({
      "message": "Guardian updated successfully",
      "guardian": {
         "id": guardian.id,
         "student_id": guardian.student_id,
         "full_name": guardian.full_name,
         "phone": guardian.phone,
         "relationship": guardian.relationship,
         "sms_enabled": guardian.sms_enabled,
         "is_active": guardian.is_active
        }
    }), 200

@app.route("/guardians/<int:guardian_id>/status", methods=["PATCH"])
def update_guardian_status(guardian_id):
   guardian = Guardian.query.get(guardian_id)

   if guardian is None:
      return jsonify({
         "message": "Guardian not found"
      }), 404

   data = request.get_json()

   if not data or "is_active" not in data:
      return jsonify({
         "message": "is_active is required"
      }), 400

   if not isinstance(data["is_active"], bool):
      return jsonify({
         "message": "is_active must be true or false"
      }), 400

   guardian.is_active = data["is_active"]

   db.session.commit()

   return jsonify({
      "message": "Guardian status updated successfully",
      "guardian": {
         "id": guardian.id,
         "student_id": guardian.student_id,
         "full_name": guardian.full_name,
         "is_active": guardian.is_active
      }
   }), 200


if __name__ == "__main__":
  app.run(port=5555, debug=True)