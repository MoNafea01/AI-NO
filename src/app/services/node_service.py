"""Node execution service orchestration layer over the engine.

Maps node type keys to real engine classes and executes them.
"""

import importlib
import logging
from typing import Any

from app.engine.compute import need_torch
from app.engine.exceptions import EngineError
from app.engine.model import Evaluator as Evaluate
from app.engine.model import FitModel, Model, Predict
from app.engine.other.custom import (
    Joiner,
    NodeLoader,
    NodeSaver,
    Splitter,
    SubflowPort,
)
from app.engine.other.dataLoader import DataLoader
from app.engine.other.inference import Request, Response, Trained
from app.engine.other.train_test_split import TrainTestSplit
from app.engine.preprocessing.fit import Fit as FitPreprocessor
from app.engine.preprocessing.fit_transform import FitTransform
from app.engine.preprocessing.preprocessor import Preprocessor
from app.engine.preprocessing.transform import Transform

logger = logging.getLogger(__name__)

# The classes of ``app.engine.nets`` go by their names: importing them loads PyTorch, which
# takes seconds and may not be installed.
NODE_CLASS_REGISTRY = {
    "data_loader": DataLoader,
    "train_test_split": TrainTestSplit,
    "joiner": Joiner,
    "splitter": Splitter,
    "model": Model,
    "fit_model": FitModel,
    "predict": Predict,
    "evaluate": Evaluate,
    "preprocessor": Preprocessor,
    "fit_preprocessor": FitPreprocessor,
    "transform": Transform,
    "fit_transform": FitTransform,
    "create_input": "InputLayer",
    "dense": "DenseLayer",
    "conv2d": "Conv2DLayer",
    "maxpool2d": "MaxPool2DLayer",
    "flatten": "FlattenLayer",
    "dropout": "DropoutLayer",
    "batchnorm": "BatchNormLayer",
    "sequential": "SequentialNet",
    "compile": "CompileModel",
    "fit_net": "FitNet",
    "extract_features": "FeatureExtractor",
    "save_node": NodeSaver,
    "load_template": NodeLoader,
    "subflow_input": SubflowPort,
    "subflow_output": SubflowPort,
    "inference_request": Request,
    "inference_trained": Trained,
    "inference_response": Response,
}


def _engine_class(node_type: str) -> type:
    found = NODE_CLASS_REGISTRY[node_type]
    if isinstance(found, str):
        need_torch()
        found = getattr(importlib.import_module("app.engine.nets"), found)
    return found


class NodeService:
    """Orchestrates node execution by delegating to the engine layer."""

    @staticmethod
    def execute_node(node_type: str, data: dict[str, Any]) -> dict[str, Any]:
        if node_type not in NODE_CLASS_REGISTRY:
            return {"message": f"Unknown node type: {node_type}", "error": True}
        try:
            cls = _engine_class(node_type)
            logger.info(f"Executing node '{node_type}' via {cls.__name__} with data {data}")
            if "params" in data and isinstance(data["params"], dict):
                logger.info(f"Node '{node_type}' params: {data['params']}")
                # User params go underneath: they must not override the execution
                # context (project_id, node_id, ports …) set by the caller.
                data = {**data["params"], **{k: v for k, v in data.items() if k != "params"}}

            node_instance = cls(**data)
            result = node_instance.execute()
            if isinstance(result, str):
                return {"message": result, "error": True}
            return result
        except EngineError as e:  # written for the user
            return {"message": str(e), "error": True}
        except Exception as e:
            logger.exception(f"Error executing node '{node_type}'")
            return {"message": f"Error: {str(e)}", "error": True}

    @staticmethod
    async def async_execute_node(node_type: str, data: dict[str, Any]) -> dict[str, Any]:
        import asyncio

        return await asyncio.to_thread(NodeService.execute_node, node_type, data)
