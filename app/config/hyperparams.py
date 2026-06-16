import yaml
from pathlib import Path
from typing import Any, Dict
from app.config.settings import settings


class HyperParamsLoader:
    _instance = None
    _params: Dict[str, Any] = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._load()
        return cls._instance

    def _load(self) -> None:
        config_path = Path(settings.HYPERPARAMS_PATH)
        if not config_path.exists():
            raise FileNotFoundError(f"Hyperparams file not found: {config_path}")
        with open(config_path, "r", encoding="utf-8") as f:
            self._params = yaml.safe_load(f)

    def reload(self) -> None:
        self._load()

    @property
    def all(self) -> Dict[str, Any]:
        return self._params

    def get(self, key: str, default: Any = None) -> Any:
        keys = key.split(".")
        value = self._params
        for k in keys:
            if isinstance(value, dict) and k in value:
                value = value[k]
            else:
                return default
        return value

    @property
    def ep_balance(self) -> Dict[str, Any]:
        return self._params.get("earth_pressure_balance", {})

    @property
    def disturbance(self) -> Dict[str, Any]:
        return self._params.get("disturbance_detection", {})

    @property
    def features(self) -> Dict[str, Any]:
        return self._params.get("feature_extraction", {})

    @property
    def ts_io(self) -> Dict[str, Any]:
        return self._params.get("time_series_io", {})

    @property
    def callback(self) -> Dict[str, Any]:
        return self._params.get("callback_push", {})


hyperparams = HyperParamsLoader()
