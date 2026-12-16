import os
import tempfile

# Must be set before `app.main` is imported anywhere.
os.environ["SUPERCHEAT_TOKEN"] = "test-token"
os.environ["SUPERCHEAT_LLM_PROVIDER"] = "mock"
os.environ["SUPERCHEAT_STT"] = "mock"
os.environ["SUPERCHEAT_DATA_DIR"] = tempfile.mkdtemp(prefix="supercheat-test-")
os.environ.pop("SUPERCHEAT_DB_KEY", None)
