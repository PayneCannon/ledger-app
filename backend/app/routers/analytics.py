from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.services.ledger import compute_analytics

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


@router.get("/summary")
def get_analytics_summary(
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
    exclude_advances: bool = Query(default=True),
    currency: str = Query(default="TWD"),
    compare: str = Query(default="yoy"),  # yoy | mom | none
    granularity: str = Query(default="auto"),  # auto | day | week | month | year
    db: Session = Depends(get_db),
):
    today = date.today()
    s_date = start_date or date(today.year, 1, 1)
    e_date = end_date or today
    if s_date > e_date:
        s_date, e_date = e_date, s_date
    return compute_analytics(
        db=db,
        start_date=s_date,
        end_date=e_date,
        exclude_advances=exclude_advances,
        currency=currency,
        compare=compare,
        granularity=granularity,
    )
