"""Create the "Garbage classification" example project in a running AI-NO.

    python examples/garbage_classification.py <folder or zip of class folders>

For one that runs in Docker, add ``--url http://127.0.0.1:8080``; it asks for your account.

It recognises the images in three ways, to compare them:

1. Neural network  - a small convolutional network takes the decision.
2. SVC             - a support vector classifier looks at the raw pixels.
3. Hybrid          - the network learns to see, the classifier takes the decision.

It asks what to make of them, unless ``--as`` says it:

project - one project with a workflow for each way.
subflow    - a published subflow for each way, to use as one node in any workflow. They take
          images and labels, and give the scores and what was trained.

A folder is only read: a random sample of it is shrunk and packed into a zip file that
is uploaded to the project.
"""

import argparse
import getpass
import io
import os
import random
import sys
import zipfile

import httpx

IMAGE_SIZE = 128
SVC_IMAGE_SIZE = 64  # it compares every pixel with every image, so small ones save minutes
FILE_NAME = "garbage_images.zip"
EXTENSIONS = (".jpg", ".jpeg", ".png", ".bmp", ".webp")


def pack(folder: str, per_class: int) -> tuple[bytes, int]:
    """A zip with at most ``per_class`` images of each subfolder, and the number of classes."""
    from PIL import Image

    pick = random.Random(42)
    buffer = io.BytesIO()
    classes = 0
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as archive:
        for label in sorted(os.listdir(folder)):
            path = os.path.join(folder, label)
            if not os.path.isdir(path):
                continue
            files = sorted(f for f in os.listdir(path) if f.lower().endswith(EXTENSIONS))
            pick.shuffle(files)
            count = 0
            for file in files:
                if count == per_class:
                    break
                try:
                    with Image.open(os.path.join(path, file)) as opened:
                        image = opened.convert("RGB")
                except OSError:
                    continue
                image.thumbnail((256, 256))
                content = io.BytesIO()
                image.save(content, "JPEG", quality=88)
                count += 1
                archive.writestr(f"{label}/{label}_{count:04}.jpg", content.getvalue())
            if count:
                classes += 1
                print(f"  {label}: {count} images")
    return buffer.getvalue(), classes


def count_classes(content: bytes) -> int:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        names = [n.split("/") for n in archive.namelist() if n.lower().endswith(EXTENSIONS)]
    return len({parts[-2] for parts in names if len(parts) > 1 and "__MACOSX" not in parts})


class Workflow:
    """Adds nodes to one workflow; ``inputs`` maps a port name to ``"node:output"``.

    In a subflow it also adds the subflow's inputs and outputs.
    """

    def __init__(self, api: httpx.Client, project_id: str, id: str, is_subflow: bool = False):
        self.api, self.project_id, self.id, self.is_subflow = api, project_id, id, is_subflow

    def add(self, name, title, column, row, inputs=None, params=None, direction="right") -> str:
        body = {
            "node_name": name,
            "displayed_name": title,
            "location_x": column * 250,
            "location_y": row * 190,
            "in_ports": inputs or {},
            "params": params or {},
            "direction": direction,
        }
        query = f"?project_id={self.project_id}&workflow_id={self.id}"
        return post(self.api, f"nodes/{query}", json=body)["id"]

    # ── Parts that the workflows share ──

    def data(self, row: float, size: int = IMAGE_SIZE) -> str:
        """The images, split into training and test rows; returns the splitter."""
        images = self.add(
            "data_loader",
            "Test images" if self.is_subflow else "Images",
            -1 if self.is_subflow else 0,
            row,
            params={"dataset_path": FILE_NAME, "image_size": size, "images_per_class": 0},
        )
        x, y = f"{images}:X", f"{images}:y"
        if self.is_subflow:
            x = self.add("subflow_input", "Images", 0, row, {"Value": x}) + ":Value"
            y = self.add("subflow_input", "Labels", 0, row + 1, {"Value": y}) + ":Value"
        return self.add(
            "train_test_splitter",
            "Train and test",
            1,
            row,
            {"X": x, "y": y},
            {"test_size": 0.2, "random_state": 42},
        )

    def network(self, split: str, classes: int, epochs: int) -> str:
        """The network of the notebook, with a smaller end; returns the fitter."""
        relu = {"activation": "relu"}
        chain = [
            ("input_layer", f"Image {IMAGE_SIZE} × {IMAGE_SIZE}", {"shape": [IMAGE_SIZE] * 2 + [3]})
        ]
        for number, filters in enumerate((32, 64, 128, 128), start=1):
            chain += [
                ("conv2d_layer", f"Conv {number}", {"filters": filters, **relu}),
                ("batchnorm_layer", f"Normalize {number}", {}),
                ("maxpool2d_layer", f"Pool {number}", {}),
            ]
        chain += [
            ("flatten_layer", "Flatten", {}),
            ("dropout_layer", "Dropout", {"rate": 0.3}),
            ("dense_layer", "Dense 128", {"units": 128, **relu}),
            ("batchnorm_layer", "Normalize 5", {}),
            ("dropout_layer", "Dropout 2", {"rate": 0.3}),
            ("dense_layer", "Classes", {"units": classes, "activation": "softmax"}),
            ("sequential_model", "Network", {}),
        ]
        # The chain goes back and forth like lines of a snake, so cables stay short.
        previous, per_row = None, 7
        for i, (name, title, params) in enumerate(chain):
            row, column = divmod(i, per_row)
            back = row % 2 == 1
            previous = self.add(
                name,
                title,
                per_row - 1 - column if back else column,
                row,
                {"layer": f"{previous}:layer"} if previous else {},
                params,
                "left" if back else "right",
            )
        compiled = self.add(
            "model_compiler",
            "Compile",
            7,
            2,
            {"model": f"{previous}:model"},
            {"optimizer": "adam", "loss": "sparse_categorical_crossentropy"},
        )
        return self.add(
            "nn_fitter",
            "Train the network",
            2,
            3.6,
            {
                "model": f"{compiled}:compiled_model",
                "X": f"{split}:x_train",
                "y": f"{split}:y_train",
            },
            {"epochs": epochs, "batch_size": 32, "validation_split": 0.1, "device": "auto"},
        )

    def score(self, model: str, test: str, split: str, column: float, row: float) -> None:
        inputs = {"Model": f"{model}:fitted_model", "X": test, "y": f"{split}:y_test"}
        for i, (metric, title) in enumerate((("accuracy", "Accuracy"), ("f1", "F1 score"))):
            score = self.add("evaluator", title, column, row + i, inputs, {"metric": metric})
            self.give(title, f"{score}:evaluation_results", column + 1, row + i)

    def give(self, title: str, value: str, column: float, row: float) -> None:
        """An output of the subflow; a project has none."""
        if self.is_subflow:
            self.add("subflow_output", title, column, row, {"Value": value})


def neural_network(flow: Workflow, classes: int, epochs: int) -> None:
    split = flow.data(3.6)
    fitted = flow.network(split, classes, epochs)
    flow.score(fitted, f"{split}:x_test", split, 3, 3.6)
    flow.give("Trained network", f"{fitted}:fitted_model", 4, 5.6)


def svc(flow: Workflow, classes: int, epochs: int) -> None:
    split = flow.data(0, size=SVC_IMAGE_SIZE)
    model = flow.add("svc", "SVC", 1, 1.2, params={"kernel": "rbf", "C": 1.0})
    fitted = flow.add(
        "model_fitter",
        "Train the SVC",
        2,
        0,
        {"Model": f"{model}:model", "X": f"{split}:x_train", "y": f"{split}:y_train"},
    )
    flow.score(fitted, f"{split}:x_test", split, 3, 0)
    flow.give("Trained SVC", f"{fitted}:fitted_model", 4, 2)


def hybrid(flow: Workflow, classes: int, epochs: int) -> None:
    split = flow.data(3.6)
    network = flow.network(split, classes, epochs)
    features = [
        flow.add(
            "feature_extractor",
            title,
            3,
            row,
            {"Fitted Model": f"{network}:fitted_model", "X": f"{split}:{part}"},
            {"layer": "last_hidden"},
        )
        for title, part, row in (
            ("Training features", "x_train", 3.6),
            ("Test features", "x_test", 4.8),
        )
    ]
    model = flow.add("svc", "SVC", 3, 6, params={"kernel": "rbf", "C": 1.0})
    fitted = flow.add(
        "model_fitter",
        "Train the SVC",
        4,
        3.6,
        {"Model": f"{model}:model", "X": f"{features[0]}:features", "y": f"{split}:y_train"},
    )
    flow.score(fitted, f"{features[1]}:features", split, 5, 3.6)
    flow.give("Trained network", f"{network}:fitted_model", 6, 5.6)
    flow.give("Trained SVC", f"{fitted}:fitted_model", 6, 6.6)


# What draws it, its name, what it does, and the size of the images it takes
WAYS = (
    (neural_network, "Neural network", "A small convolutional network decides", IMAGE_SIZE),
    (svc, "SVC", "A support vector classifier looks at the raw pixels", SVC_IMAGE_SIZE),
    (hybrid, "Hybrid", "The network learns to see, an SVC decides", IMAGE_SIZE),
)


def post(api: httpx.Client, path: str, **body) -> dict:
    response = api.post(path, **body)
    response.raise_for_status()
    return response.json()


def upload(api: httpx.Client, project_id: str, content: bytes) -> None:
    file = (FILE_NAME, content, "application/zip")
    post(api, f"files/?project_id={project_id}", files={"file": file})


def build_project(api: httpx.Client, content: bytes, classes: int, epochs: int) -> str:
    """One project with a workflow for each way; returns its page."""
    about = "One set of images, three ways to recognise them"
    body = {"name": "Garbage classification", "description": about}
    project_id = post(api, "projects/", json=body)["id"]
    upload(api, project_id, content)
    for number, (draw, name, _, _) in enumerate(WAYS, start=1):
        body = {"name": f"{number}. {name}"}
        workflow_id = post(api, f"workflows/{project_id}/", json=body)["id"]
        draw(Workflow(api, project_id, workflow_id), classes, epochs)
    return f"projects/{project_id}"


def build_subflows(api: httpx.Client, content: bytes, classes: int, epochs: int) -> list[str]:
    """A published subflow for each way, with the images connected to try it; returns their pages."""
    pages = []
    for draw, name, about, size in WAYS:
        about += f". Takes images of {size} × {size}"
        about += "" if draw is svc else f" in {classes} classes"
        body = {"name": f"Garbage: {name}", "description": about}
        subflow_id = post(api, "subflows/", json=body)["id"]
        upload(api, subflow_id, content)
        # A new subflow has a workflow with an input and an output; this one draws its own.
        nodes = api.get("nodes/", params={"project_id": subflow_id})
        nodes.raise_for_status()
        for node in nodes.json():
            api.delete(f"nodes/{node['id']}").raise_for_status()
        workflows = api.get(f"workflows/{subflow_id}/")
        workflows.raise_for_status()
        workflow_id = workflows.json()[0]["id"]
        draw(Workflow(api, subflow_id, workflow_id, is_subflow=True), classes, epochs)
        note = {"note": "Made by the example, not run yet", "untested": True}
        post(api, f"subflows/{subflow_id}/publish", json=note)
        pages.append(f"subflows/{subflow_id}")
    return pages


def sign_in(api: httpx.Client, email: str | None) -> None:
    """Use an account, on a server that has accounts; the local edition does not."""
    if api.get("projects/").status_code != 401:
        return
    email = email or input("Email of your AI-NO account: ")
    form = {"username": email, "password": getpass.getpass("Password (not shown): ")}
    response = api.post("auth/login", data=form)
    if response.status_code == 401:
        sys.exit("Incorrect email or password")
    response.raise_for_status()
    api.headers["Authorization"] = f"Bearer {response.json()['access_token']}"


def ask_kind() -> str:
    """What to make; a project if there is nobody to ask."""
    print("What should the example make?")
    print("  1. project: one project with three workflows")
    print("  2. subflow: three subflows, each one node in the workflows that use it")
    answers = {
        "": "project",
        "1": "project",
        "project": "project",
        "2": "subflow",
        "subflow": "subflow",
    }
    try:
        while (answer := input("1 or 2 [1]: ").strip().lower()) not in answers:
            print("Type 1 or 2")
    except EOFError:
        print()
        return "project"
    return answers[answer]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("images", help="folder or zip file with one folder of images per class")
    parser.add_argument(
        "--as",
        dest="kind",
        choices=("project", "subflow"),
        help="make one project with three workflows, or three subflows; asks if left out",
    )
    parser.add_argument("--per-class", type=int, default=200, help="images taken of each class")
    parser.add_argument("--epochs", type=int, default=8)
    parser.add_argument("--url", default="http://127.0.0.1:8900", help="address of AI-NO")
    parser.add_argument("--email", help="your account, on a server that has accounts")
    args = parser.parse_args()
    kind = args.kind or ask_kind()

    if os.path.isdir(args.images):
        print(f"Packing up to {args.per_class} images of each class:")
        content, classes = pack(args.images, args.per_class)
    else:
        with open(args.images, "rb") as f:
            content = f.read()
        classes = count_classes(content)
    if classes < 2:
        sys.exit("Found fewer than two folders with images")

    with httpx.Client(base_url=f"{args.url}/api/v1/", timeout=120) as api:
        try:
            api.get("health").raise_for_status()
        except httpx.HTTPError:
            sys.exit(
                f"AI-NO is not running at {args.url}. Start it, or give its address with --url"
            )
        sign_in(api, args.email)
        if kind == "subflow":
            pages = build_subflows(api, content, classes, args.epochs)
        else:
            pages = [build_project(api, content, classes, args.epochs)]
    for page in pages:
        print(f"Done: {args.url}/{page}")
    if kind == "subflow":
        print("They are under Subflows in the Saved tab of every workflow.")


if __name__ == "__main__":
    main()
