# About

This is a half vibe-coded MCP implementation that uses an ODBC connection string to power
the MCP server.


How to use:

(first configure, `.env`)

Then:
```bash
make install
make run
```


Configure claude:

```
claude mcp add --transport sse odb http://localhost:8081/sse
```

## Potential next steps

- Make tools smarter, do more introspection to generate more specific tools for the data set.
- Correctly implement resources. Right now, only tools actually work.