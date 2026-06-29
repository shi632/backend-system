# WFMS Backend

This is the backend for the Merix AI project. It is built using FastAPI and can be set up either with Docker or manually without Docker.

## Getting Started

### Prerequisites

Make sure you have the following installed on your machine:

-   [Git](https://github.com)
-   [Docker](https://www.docker.com/) (if setting up with Docker)
-   [Python 3.12](https://www.python.org/downloads/)

### Steps to Set Up the Project

1. **Clone the repository:**

    Run the following command to clone the repository to your local machine:

    ```bash
    git clone https://github.com/Atvantiq-soft/WFMS_Backend.git
    git checkout main
    ```

2. **Move to the project directory:**

    Change the directory to the cloned project:

    ```bash
    cd WFMS_Backend
    ```

3. **Create the `.env` file:**

    Create a `.env` file in the root directory:

    ```bash
    touch .env
    ```

4. **Add database configuration to the `.env` file:**

    Open the `.env` file and add the following database configuration variables:

    ```plaintext
    # Server Configurations
    HOST=0.0.0.0
    PORT=8000

    # Allowed Origin
    ALLOWED_ORIGINS=

    # Database Configurations
    DIALECT=postgresql
    DB_HOST=
    DB_NAME=
    DB_USER=
    DB_PASSWORD=
    DB_PORT=

    #JWT Secret
    JWT_SECRET=
    ```

5. **Set up the project (choose one of the following):**

    - **Option 1: Set up with Docker**

        If you're using Docker, run the following command to set up the services:

        ```bash
        docker compose up -d
        ```

    - **Option 2: Set up without Docker**

        If you're not using Docker, follow these steps:

        1. Create a virtual environment:

            ```bash
            python3 -m venv env
            ```

        2. Activate the virtual environment:

            ```bash
            Ubuntu/Mac:
               source env/bin/activate

            Windows:
               env\Scripts\activate

            ```

        3. Install the required dependencies:

            ```bash
            pip install -r requirements.txt
            ```

        4. Start the FastAPI server:

            ```bash
            uvicorn app.main:app --port=8000 --host="0.0.0.0" --reload
            ```

The backend should now be running on `http://0.0.0.0:8000`.
