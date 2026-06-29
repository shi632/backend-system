# OpenAPI Mock API Workflow

## Overview

This directory contains the modular OpenAPI specification for the Clinical Trial project.
We use [Prism](https://github.com/stoplightio/prism) to provide a mock API server for frontend development and testing.

---

## How to Use the Mock API

### 1. Install Prism

```sh
npm install -g @stoplight/prism-cli
```

### 2. Start the Mock Server

```sh
prism mock openapi.yaml --host 0.0.0.0
```

Or with Docker (recommended for sharing with a team):

```sh
docker run -d -p 4010:4010 -v /absolute/path/to/openapi:/openapi stoplight/prism:4 mock /openapi/openapi.yaml --host 0.0.0.0
```

> The `--host 0.0.0.0` option ensures Prism listens on all network interfaces.

---

### 3. Serve API Documentation (Swagger UI)

```sh
docker run -d -p 8080:8080 -e SWAGGER_JSON=/openapi/openapi.yaml -v /absolute/path/to/openapi:/openapi swaggerapi/swagger-ui
```

-   Visit [http://0.0.0.0:8080](http://0.0.0.0:8080) for interactive docs.

---

### 4. Explore the API

-   View `openapi.yaml` in [Swagger Editor](https://editor.swagger.io/) or [Redoc](https://redocly.github.io/redoc/) to see endpoints, request, and response formats.
-   Test endpoints using Postman, curl, or your browser (e.g., `http://localhost:4010/login`).

---

### 5. Add or Update Endpoints

-   Add new endpoint files in `paths/`.
-   Add or update schemas in `components/schemas.yaml`.
-   Reference new endpoints in `openapi.yaml`.
-   **Restart Prism** after making changes.

---

### 6. Switching to the Real Backend

When the backend is ready, change your frontend API base URL from `http://localhost:4010` to the real backend server URL.

---

## Notes

-   No need to deploy the mock server unless a shared/staging mock API is required.
-   For questions or updates, contact the backend or API design team.
