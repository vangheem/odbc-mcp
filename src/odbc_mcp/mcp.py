import asyncio
import json
import logging
import uuid
from typing import Any, Literal

import pyodbc
import uvicorn
from fastapi import FastAPI, Request
from pydantic import BaseModel
from starlette.responses import JSONResponse, StreamingResponse

from odbc_mcp.settings import env_settings


def detect_database_type(cursor):
    """Detect the database type based on available system tables/schemas"""
    try:
        # Try SQLite first
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' LIMIT 1")
        return "sqlite"
    except:
        pass

    try:
        # Try standard SQL information_schema (PostgreSQL, MySQL, SQL Server, etc.)
        cursor.execute("SELECT table_name FROM information_schema.tables LIMIT 1")
        return "standard_sql"
    except:
        pass

    return "unknown"


def get_tables_query(db_type):
    """Get the appropriate query to list tables for the database type"""
    if db_type == "sqlite":
        return "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    elif db_type == "standard_sql":
        return "SELECT table_name FROM information_schema.tables WHERE table_type = 'BASE TABLE'"
    else:
        raise ValueError(f"Unsupported database type: {db_type}")


def get_columns_info(cursor, table_name, db_type):
    """Get column information for a table based on database type"""
    if db_type == "sqlite":
        cursor.execute(f"PRAGMA table_info({table_name})")
        columns = []
        for col_row in cursor.fetchall():
            # PRAGMA table_info returns: cid, name, type, notnull, dflt_value, pk
            columns.append(
                {
                    "name": col_row[1],  # name
                    "data_type": col_row[2],  # type
                    "nullable": col_row[3] == 0,  # notnull (0 = nullable, 1 = not null)
                    "default": col_row[4],  # dflt_value
                    "primary_key": col_row[5] > 0,  # pk
                }
            )
        return columns
    elif db_type == "standard_sql":
        cursor.execute(
            """
            SELECT column_name, data_type, is_nullable, column_default
            FROM information_schema.columns 
            WHERE table_name = ?
            ORDER BY ordinal_position
        """,
            table_name,
        )
        columns = []
        for col_row in cursor.fetchall():
            columns.append(
                {
                    "name": col_row[0],
                    "data_type": col_row[1],
                    "nullable": col_row[2] == "YES",
                    "default": col_row[3],
                }
            )
        return columns
    else:
        raise ValueError(f"Unsupported database type: {db_type}")


def validate_table_exists(cursor, table_name, db_type):
    """Validate that a table exists"""
    if db_type == "sqlite":
        cursor.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name = ? AND name NOT LIKE 'sqlite_%'",
            table_name,
        )
    elif db_type == "standard_sql":
        cursor.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_name = ? AND table_type = 'BASE TABLE'",
            table_name,
        )
    else:
        raise ValueError(f"Unsupported database type: {db_type}")

    return cursor.fetchone() is not None


def validate_column_exists(cursor, table_name, column_name, db_type):
    """Validate that a column exists in a table"""
    if db_type == "sqlite":
        cursor.execute(f"PRAGMA table_info({table_name})")
        column_names = [row[1] for row in cursor.fetchall()]
        return column_name in column_names
    elif db_type == "standard_sql":
        cursor.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = ? AND column_name = ?",
            table_name,
            column_name,
        )
        return cursor.fetchone() is not None
    else:
        raise ValueError(f"Unsupported database type: {db_type}")


def build_select_query(table_name, limit, primary_key_column=None, db_type="standard_sql"):
    """Build a SELECT query with proper LIMIT syntax for the database type"""
    base_query = f"SELECT * FROM [{table_name}]"

    if primary_key_column:
        base_query += f" WHERE [{primary_key_column}] = ?"

    if db_type == "sqlite" or db_type == "standard_sql":
        base_query += f" LIMIT {limit}"

    return base_query


logger = logging.getLogger(__name__)

app = FastAPI()


class SSEMessageReactor:
    def __init__(self):
        self.queue = asyncio.Queue()

    def push_message(self, mid: int, message: dict):
        self.queue.put_nowait({"jsonrpc": "2.0", "id": mid, "result": message})

    async def message_generator(self):
        while True:
            message = await self.queue.get()
            yield f"data: {json.dumps(message)}\n\n"


_message_reactors: dict[str, SSEMessageReactor] = {}


@app.get("/sse")
async def sse_endpoint(request: Request):
    session_id = uuid.uuid4().hex

    async def generator():
        yield f"event: endpoint\ndata: /messages?session_id={session_id}\n\n"
        try:
            reactor = SSEMessageReactor()
            _message_reactors[session_id] = reactor
            async for message in reactor.message_generator():
                yield message
        finally:
            _message_reactors.pop(session_id, None)

    return StreamingResponse(generator(), media_type="text/event-stream")


class MessageRequest(BaseModel):
    method: (
        Literal[
            "initialize",
            "notifications/initialized",
            "prompts/list",
            "tools/list",
            "resources/list",
            "resources/read",
            "tools/call",
        ]
        | str
    )

    params: dict[str, Any] | None = None
    jsonrpc: str = "2.0"
    id: int = -1


class InitializeResponse(BaseModel):
    protocolVersion: str
    capabilities: dict
    serverInfo: dict


class ToolData(BaseModel):
    name: str
    title: str
    description: str
    inputSchema: dict
    outputSchema: dict


class ToolListResponse(BaseModel):
    tools: list[ToolData]


class ResourceData(BaseModel):
    uri: str
    name: str
    description: str
    mimeType: str


class ResourceListResponse(BaseModel):
    resources: list[ResourceData]


def get_odbc_tools() -> list[ToolData]:
    return [
        ToolData(
            name="get_tables",
            title="Get Database Tables",
            description="List all tables in the database with their columns",
            inputSchema={"type": "object", "properties": {}},
            outputSchema={
                "type": "object",
                "properties": {
                    "tables": {"type": "array", "description": "List of tables with their column information"}
                },
            },
        ),
        ToolData(
            name="get_table_data",
            title="Get Table Data",
            description="Retrieve data from a specific table with optional filtering",
            inputSchema={
                "type": "object",
                "properties": {
                    "table_name": {"type": "string", "description": "Name of the table to query"},
                    "primary_key_column": {
                        "type": "string",
                        "description": "Optional primary key column name for filtering",
                    },
                    "primary_key_value": {"type": "string", "description": "Optional primary key value for filtering"},
                    "limit": {
                        "type": "integer",
                        "description": "Optional limit for number of rows to return",
                        "default": 100,
                    },
                },
                "required": ["table_name"],
            },
            outputSchema={
                "type": "object",
                "properties": {
                    "rows": {"type": "array", "description": "Table data rows"},
                    "columns": {"type": "array", "description": "Column names"},
                },
            },
        ),
    ]


async def get_database_tables() -> dict:
    try:
        conn = pyodbc.connect(env_settings.connection_string)
        cursor = conn.cursor()

        # Detect database type
        db_type = detect_database_type(cursor)

        # Get all tables using appropriate query
        tables_query = get_tables_query(db_type)
        cursor.execute(tables_query)
        table_names = [row[0] for row in cursor.fetchall()]

        tables = []
        for table_name in table_names:
            # Get columns for each table using database-specific method
            columns = get_columns_info(cursor, table_name, db_type)
            tables.append({"name": table_name, "columns": columns})

        conn.close()
        return {"tables": tables}
    except Exception as e:
        logger.exception("Error fetching database tables")
        return {"error": str(e)}


async def get_table_data(
    table_name: str, primary_key_column: str = None, primary_key_value: str = None, limit: int = 100
) -> dict:
    try:
        conn = pyodbc.connect(env_settings.connection_string)
        cursor = conn.cursor()

        # Detect database type
        db_type = detect_database_type(cursor)

        # Validate table exists
        if not validate_table_exists(cursor, table_name, db_type):
            conn.close()
            return {"error": f"Table '{table_name}' not found"}

        # Validate column exists if specified
        if primary_key_column:
            if not validate_column_exists(cursor, table_name, primary_key_column, db_type):
                conn.close()
                return {"error": f"Column '{primary_key_column}' not found in table '{table_name}'"}

        # Build and execute query
        params = []
        if primary_key_column and primary_key_value:
            query = build_select_query(table_name, limit, primary_key_column, db_type)
            params.append(primary_key_value)
        else:
            query = build_select_query(table_name, limit, None, db_type)

        cursor.execute(query, params)

        columns = [column[0] for column in cursor.description]
        rows = cursor.fetchall()
        result = {"columns": columns, "rows": [list(row) for row in rows]}

        conn.close()
        return result
    except Exception as e:
        logger.exception(f"Error fetching data from table '{table_name}'")
        return {"error": str(e)}


async def get_database_resources(primary_key_value: str = None) -> dict:
    try:
        conn = pyodbc.connect(env_settings.connection_string)
        cursor = conn.cursor()

        # Detect database type and get all tables
        db_type = detect_database_type(cursor)
        tables_query = get_tables_query(db_type)
        cursor.execute(tables_query)
        table_names = [row[0] for row in cursor.fetchall()]

        resources = []

        if primary_key_value:
            # If a primary key value is provided, create specific record resources
            for table_name in table_names:
                # Get primary key columns for this table
                columns = get_columns_info(cursor, table_name, db_type)
                pk_columns = [col for col in columns if col.get("primary_key", False)]

                if pk_columns:
                    pk_column = pk_columns[0]["name"]  # Use first primary key column

                    # Check if record exists
                    cursor.execute(f"SELECT COUNT(*) FROM [{table_name}] WHERE [{pk_column}] = ?", primary_key_value)
                    if cursor.fetchone()[0] > 0:
                        resources.append(
                            ResourceData(
                                uri=f"table://{table_name}/{pk_column}/{primary_key_value}",
                                name=f"{table_name} Record {primary_key_value}",
                                description=f"Record with {pk_column}={primary_key_value} from {table_name} table",
                                mimeType="application/json",
                            )
                        )
        else:
            # No primary key value provided, return table-level resources
            for table_name in table_names:
                resources.append(
                    ResourceData(
                        uri=f"table://{table_name}",
                        name=f"{table_name} Table",
                        description=f"All records from the {table_name} table",
                        mimeType="application/json",
                    )
                )

        conn.close()
        return {"resources": [resource.model_dump(mode="json") for resource in resources]}
    except Exception as e:
        logger.exception("Error fetching database resources")
        return {"error": str(e)}


async def read_resource(uri: str) -> dict:
    try:
        if not uri.startswith("table://"):
            return {"error": "Invalid resource URI"}

        uri_parts = uri[8:].split("/")  # Remove "table://" prefix
        if len(uri_parts) < 1:
            return {"error": "Invalid resource URI format"}

        table_name = uri_parts[0]

        conn = pyodbc.connect(env_settings.connection_string)
        cursor = conn.cursor()

        # Detect database type and validate table exists
        db_type = detect_database_type(cursor)
        if not validate_table_exists(cursor, table_name, db_type):
            conn.close()
            return {"error": f"Table '{table_name}' not found"}

        if len(uri_parts) == 3:
            # Specific record: table://table_name/pk_column/pk_value
            pk_column, pk_value = uri_parts[1], uri_parts[2]

            # Validate column exists
            if not validate_column_exists(cursor, table_name, pk_column, db_type):
                conn.close()
                return {"error": f"Column '{pk_column}' not found in table '{table_name}'"}

            cursor.execute(f"SELECT * FROM [{table_name}] WHERE [{pk_column}] = ?", pk_value)
            row = cursor.fetchone()

            if row:
                columns = [column[0] for column in cursor.description]
                result = {
                    "contents": [
                        {"uri": uri, "mimeType": "application/json", "text": json.dumps(dict(zip(columns, list(row))))}
                    ]
                }
            else:
                result = {"error": f"Record not found"}
        else:
            # Entire table: table://table_name
            query = build_select_query(table_name, 100, None, db_type)
            cursor.execute(query)
            rows = cursor.fetchall()
            columns = [column[0] for column in cursor.description]

            data = [dict(zip(columns, list(row))) for row in rows]
            result = {"contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps(data)}]}

        conn.close()
        return result
    except Exception as e:
        logger.exception(f"Error reading resource '{uri}'")
        return {"error": str(e)}


@app.post("/messages", status_code=202)
async def handle_message(body: MessageRequest, session_id: str):
    print(f"getting {body.method} for session {session_id}")
    reactor = _message_reactors.get(session_id)
    if reactor is None:
        return JSONResponse(content={"error": "Invalid session_id"}, status_code=400)

    if body.method == "initialize":
        reactor.push_message(
            body.id,
            InitializeResponse(
                protocolVersion="2025-03-26",
                capabilities={
                    "experimental": {},
                    "prompts": {"listChanged": False},
                    "resources": {"subscribe": False, "listChanged": False},
                    "tools": {"listChanged": False},
                },
                serverInfo={"name": "odbc-mcp", "version": "1.0.0"},
            ).model_dump(mode="json"),
        )
    elif body.method == "prompts/list":
        reactor.push_message(body.id, {"prompts": []})
    elif body.method == "tools/list":
        tools = get_odbc_tools()
        reactor.push_message(
            body.id,
            {"tools": [tool.model_dump(mode="json") for tool in tools]},
        )
    elif body.method == "resources/list":
        params = body.params or {}
        primary_key_value = params.get("primary_key_value")
        result = await get_database_resources(primary_key_value)
        reactor.push_message(body.id, result)
    elif body.method == "resources/read":
        params = body.params or {}
        uri = params.get("uri", "")
        result = await read_resource(uri)
        reactor.push_message(body.id, result)
    elif body.method == "tools/call":
        params = body.params or {}
        name = params.get("name")
        arguments = params.get("arguments", {})

        try:
            if name == "get_tables":
                result = await get_database_tables()
            elif name == "get_table_data":
                result = await get_table_data(
                    arguments.get("table_name", ""),
                    arguments.get("primary_key_column"),
                    arguments.get("primary_key_value"),
                    arguments.get("limit", 100),
                )
            else:
                result = {"error": f"Unknown tool: {name}"}

            reactor.push_message(
                body.id,
                {
                    "isError": "error" in result,
                    "content": [{"type": "text", "text": json.dumps(result)}],
                },
            )
        except Exception as exc:
            logger.warning(f"Error executing tool {name}", exc_info=True)
            result = {
                "content": [{"type": "text", "text": f"Error executing tool {name}: {str(exc)}"}],
                "isError": True,
            }
            reactor.push_message(body.id, result)
    elif body.method == "notifications/initialized":
        pass
    else:
        logger.warning(f"Unknown method: {body.method}")

    logger.info(f"Received message: {body}")
    return {"status": "received"}


def main():
    uvicorn.run(app, host=env_settings.host, port=env_settings.port)
