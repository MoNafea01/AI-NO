from ..base_node import SAVING_DIR, BaseNode, build_save_path
from ..finite import data_problem
from ..repositories.execution import EnginePersistence
from ..utils import PayloadBuilder, model_input
from .network import as_network


class FeatureExtractor(BaseNode):
    """Turns data into the features a trained network has learned to see.

    Connected to a classic model, such as a support vector classifier, this makes a hybrid:
    the network reads the images and the model takes the decision.
    """

    def execute(self):
        model_ref, data_ref = self.in_ports.get("Fitted Model"), self.in_ports.get("X")
        if not model_ref or not data_ref:
            return "Feature extraction needs a fitted network and X. Please connect both."
        try:
            network = as_network(EnginePersistence.load_output(model_ref, self.project_id))
            data = EnginePersistence.load_output(data_ref, self.project_id)
            if data is None:
                return "X has no data. Run the node it comes from first."
            if problem := data_problem(network, data):
                return problem
            features = network.features(
                model_input(network, data), self.params.get("layer") or "last_hidden"
            )
        except Exception as e:
            return f"Could not extract features: {e}"

        payload = PayloadBuilder.build_payload(
            f"{features.shape[1]} features per row",
            features,
            "feature_extractor",
            node_type="transformer",
            task="extract_features",
            node_id=self.node_id,
            project_id=self.project_id,
        )
        EnginePersistence.save_result(
            payload, build_save_path(SAVING_DIR, self.project_id, self.workflow_id)
        )
        payload.pop("node_data", None)
        self.payload = payload
        return payload
