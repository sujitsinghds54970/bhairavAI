import pytest
from pydantic import ValidationError

from src.core.config import Settings


def test_connection_urls_load_from_secret_files_without_repr_leak(tmp_path) -> None:
    database_url = "postgresql+asyncpg://test-user:test-password@db:5432/testdb"
    redis_url = "rediss://test-user:test-password@cache:6380/0"
    database_file = tmp_path / "database-url"
    redis_file = tmp_path / "redis-url"
    database_file.write_text(database_url, encoding="utf-8")
    redis_file.write_text(redis_url, encoding="utf-8")

    settings = Settings(
        _env_file=None,
        database_url_file=database_file,
        redis_url_file=redis_file,
    )

    assert settings.database_url == database_url
    assert settings.redis_url == redis_url
    assert database_url not in repr(settings)
    assert redis_url not in repr(settings)


def test_missing_database_secret_file_fails_without_url_in_error(tmp_path) -> None:
    error_url = "postgresql+asyncpg://test-user:test-password@db:5432/testdb"

    with pytest.raises(ValidationError) as error:
        Settings(
            _env_file=None,
            database_url=error_url,
            database_url_file=tmp_path / "missing",
        )

    assert "DATABASE_URL_FILE could not be read" in str(error.value)
    assert error_url not in str(error.value)


def test_redis_url_requires_redis_scheme_and_hides_input_on_error() -> None:
    invalid_url = "https://user:password@cache.example.test"

    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None, redis_url=invalid_url)

    assert "REDIS_URL must use redis://" in str(error.value)
    assert invalid_url not in str(error.value)
