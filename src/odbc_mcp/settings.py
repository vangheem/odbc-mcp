import os

from pydantic import ConfigDict
from pydantic_settings import BaseSettings


class ODBCSettings(BaseSettings):
    model_config = ConfigDict(extra="ignore")

    connection_string: str
    host: str = "0.0.0.0"
    port: int = 8081


env_settings = ODBCSettings(_env_file=os.getenv("ENV_FILE", ".env"))