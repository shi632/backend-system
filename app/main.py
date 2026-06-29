from fastapi import FastAPI

# from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from slowapi.errors import RateLimitExceeded

# from pyinstrument import Profiler
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.config import origins  # This loads envs before anything else
from app.utils.logging_config import configure_logging

configure_logging()

from app.database.redis_client import RedisClient
from app.exceptions import (  # Import handlers
    custom_http_exception_handler,
    generic_exception_handler,
    rate_limit_exceeded_handler,
    validation_exception_handler,
)
from app.utils import json_encoders  # noqa: F401  -- installs UTC datetime encoder
from app.utils.rate_limit import limiter
from app.routers import (
    activities,
    attendance,
    circles,
    claims,
    clients,
    connection_request,
    employee,
    features,
    geo_tracking,
    landing_page,
    login,
    inventory,
    main,
    notifications,
    projects,
    purchase_order,
    roles,
    salary,
    sites,
    types,
    vendor_trips,
    vendors,
    wcc,
    webhooks,
    work,
    work_done,
    invoice,
    budgets,
    dashboard,
    reports,
)

app = FastAPI()
app.state.limiter = limiter
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
# Middleware for CORS

# Register exception handlers
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)
app.add_exception_handler(Exception, generic_exception_handler)
app.add_exception_handler(StarletteHTTPException, custom_http_exception_handler)


# Include routers
app.include_router(main.router)
app.include_router(login.router)
app.include_router(landing_page.router, tags=["Landing Page"])

app.include_router(
    connection_request.router,
    prefix="/connection",
    tags=["Connection Request"],
)

app.include_router(employee.router, prefix="/employee", tags=["Employee"])

app.include_router(roles.router, prefix="/roles", tags=["Roles"])

app.include_router(features.router)

app.include_router(circles.router, prefix="/circle", tags=["Circles"])

app.include_router(projects.router, prefix="/project", tags=["Projects"])

app.include_router(sites.router, prefix="/site", tags=["Sites"])

app.include_router(clients.router, prefix="/client", tags=["Clients"])

app.include_router(types.router, prefix="/type", tags=["Types"])

app.include_router(activities.router, prefix="/activity", tags=["Activities"])

app.include_router(work.router, prefix="/work", tags=["Work Management"])

app.include_router(work_done.router, prefix="/wd", tags=["Work Done"])

app.include_router(wcc.router, prefix="/wcc", tags=["WCC"])

app.include_router(
    attendance.router, prefix="/attendance", tags=["Attendance Management"]
)

app.include_router(claims.router, prefix="/claim", tags=["Claims Management"])

app.include_router(purchase_order.router, prefix="/po", tags=["Purchase Orders"])

app.include_router(invoice.router, prefix="/invoice", tags=["Invoice"])


app.include_router(vendors.router, prefix="/vendor", tags=["Vendors"])

app.include_router(vendor_trips.router, prefix="/vendor/trips", tags=["Vendor Trips (Mileage)"])

app.include_router(inventory.router, prefix="/inventory", tags=["Inventory"])

app.include_router(salary.router, prefix="/salary", tags=["Salary Management"])

app.include_router(geo_tracking.router, prefix="/geo-tracking", tags=["Geo Tracking"])

app.include_router(
    notifications.router, prefix="/notifications", tags=["Notifications"]
)

app.include_router(webhooks.router, prefix="/webhooks", tags=["Webhooks"])
app.include_router(budgets.router, prefix="/budget", tags=["Budget Planning and Resource Management"])

app.include_router(dashboard.router, prefix="/dashboard", tags=["Dashboard"])

app.include_router(reports.router, prefix="/reports", tags=["Reports"])


@app.on_event("startup")
async def startup_event():
    # Initialize Redis connection and store in app state for global access
    await RedisClient.init()
    app.state.redis = RedisClient.get()


@app.on_event("shutdown")
async def shutdown_event():
    # Properly close Redis connection on application shutdown
    await RedisClient.close()


# @app.middleware("http")
# async def pyinstrument_middleware(request: Request, call_next):
#     profiler = Profiler()
#     profiler.start()
#     response = await call_next(request)
#     profiler.stop()
#     print(profiler.output_text(unicode=True, color=True))
#     return response
