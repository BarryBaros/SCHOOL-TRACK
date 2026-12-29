from extensions import db

class Term(db.Model):
  __tablename__= "terms"

  __table_args__ = (
    db.CheckConstraint(
      "end_date >= start_date",
      name="check_term_dates"
    ),
  )
  
  id = db.Column(db.Integer, primary_key=True)

  name = db.Column(db.String(50), nullable=False)

  start_date = db.Column(db.Date, nullable=False)
  end_date = db.Column(db.Date, nullable=False)

  is_active = db.Column(db.Boolean, default=False, nullable=False)
