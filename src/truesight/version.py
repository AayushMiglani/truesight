from importlib.metadata import PackageNotFoundError, version

DISTRIBUTION = "truesight-agent"

try:
    __version__ = version(DISTRIBUTION)
except PackageNotFoundError:
    __version__ = "0.0.0"
