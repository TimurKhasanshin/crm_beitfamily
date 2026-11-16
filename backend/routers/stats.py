from datetime import datetime

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from auth import get_current_agent
from database import get_db
from models import Agent, Client, Property, Showing
from schemas import AgentStats

router = APIRouter(prefix="/stats", tags=["stats"])


@router.get("/agent", response_model=AgentStats)
def agent_stats(
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    now = datetime.utcnow()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    total_props = db.query(Property).filter(Property.agent_id == agent.id).count()
    active_props = db.query(Property).filter(
        Property.agent_id == agent.id, Property.status == "active"
    ).count()
    total_clients = db.query(Client).filter(Client.agent_id == agent.id).count()

    showings_month = db.query(Showing).filter(
        Showing.agent_id == agent.id,
        Showing.scheduled_at >= month_start,
    ).count()

    deals_month = db.query(Showing).filter(
        Showing.agent_id == agent.id,
        Showing.scheduled_at >= month_start,
        Showing.status == "done",
    ).count()

    career_deals = db.query(Showing).filter(
        Showing.agent_id == agent.id,
        Showing.status == "done",
    ).count()

    return AgentStats(
        total_properties=total_props,
        active_properties=active_props,
        total_clients=total_clients,
        showings_this_month=showings_month,
        deals_this_month=deals_month,
        career_deals=career_deals,
    )
