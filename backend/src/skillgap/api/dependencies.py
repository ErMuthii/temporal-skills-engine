from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from skillgap.database.session import get_session

DatabaseSession = Annotated[AsyncSession, Depends(get_session)]
