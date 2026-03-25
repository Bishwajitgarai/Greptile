import pytest
import sys

if __name__ == "__main__":
    print("Running Greptile Engine Test Suite...")
    sys.exit(pytest.main(["-v", "app/tests/"]))
