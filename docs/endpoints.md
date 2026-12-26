# Endpoints, phase 1: design

Status: approved. All the parts of the order of work are built. Scope: an inference flow answers requests on the user's own computer.

Training and inference are **two separate parts** of AI-NO. A training workflow can
make the first draft of an inference flow, but only an inference flow is ever published.

## What the user does

1. Trains a workflow, as today.
2. Chooses **Create inference flow** on its Model Predictor or on its fitter. AI-NO makes the flow and opens it.
3. Looks at what was made, changes it if needed, and tries it with a sample row.
4. Chooses **Publish** and gets an address and a key.

An inference flow can also be made empty in **Inference**, next to Projects and Subflows, and built by hand.

## What the draft contains

AI-NO follows the data back from the chosen node to where it was loaded, and copies only what a request needs:

| In the training workflow | In the draft |
|---|---|
| Data Loader, or a Loader that gives data | Request, with the same columns and a row of the data as the sample |
| Train Test Split | Left out; what was before it is connected to what comes after it |
| Fit Transform, or a preprocessor and its fitter | Trained (the fitted preprocessor) and a Data Transformer |
| Data Transformer | The same, with its fitted preprocessor in a Trained node |
| A model or network and its fitter | Trained (the fitted model) and a Model Predictor |
| Feature Extractor | The same, with its network in a Trained node |
| Evaluator, Saver, and what does not lead to the chosen node | Left out |
| Anything else on the way, such as a Joiner | Left out, with the cable open there and a note that says what is missing |

- The draft is a copy. Changing it never changes the training workflow, and the other way round.
- It takes its own copies of the trained results, so nothing has to be saved first. A result that is missing or out of date
  stops it, and the message says to run the workflow.
- The page lists what was left out and why. **The user decides if the flow is right**; AI-NO publishes nothing by itself.
- Doing it again after a new training offers two choices: a new flow, or only the new trained results in the flow that was made
  before, which keeps the user's changes. Either way, the endpoint changes only with Publish.

The tests make drafts from Iris, from the Model Predictor and from the fitter, with an SVC and a network, scaled before and
after the split. In all of them the draft gives raw rows the same predictions as the training did.

## The nodes of an inference flow

Only what makes sense for a request can be added. The server refuses the rest too, also in an import or a sync.

| Node | Use |
|---|---|
| Request (new) | The input: the names and types of the columns, and a sample row to try the flow |
| Trained (new) | A saved fitted model or fitted preprocessor. It offers those of all projects, and says which one each is from |
| Data Transformer | Transforms with a fitted preprocessor |
| Model Predictor | Predicts with a fitted model |
| Feature Extractor | Features of a trained network |
| Response (new) | What the endpoint answers |

Not there: Data Loader, Train Test Split, Model Fitter, Network Fitter, Preprocessor Fitter, Fit Transform, Evaluator,
models and preprocessors that are not trained, network layers, and Saver. **Nothing in an inference flow can learn.**

Trained is a node of its own and not the Loader, because a Loader also gives data and things that are not trained.

## Checks

A flow that was built or changed by hand can leave something out that the training did. Publishing refuses what is certainly wrong:

- a Request or a Response that is missing, or a node that is not connected;
- a number of columns other than the model or preprocessor was trained with;
- a sample row that gives an error.

It **warns** about what is probably wrong. The common mistake is to forget the scaler: the number of columns is right,
there is no error, and every answer is wrong. So a result that is saved also keeps which preprocessors its training data
went through. If the inference flow leaves one out, Publish says so:
"SVC was trained on data from Standard Scaler, but this flow does not use it." The user can publish anyway.

It knows a preprocessor by what is in it, not by its name, so one that was fitted on other data is noticed too. It also
warns about a preprocessor that the training did not have, about another order, and when it is not known what the data
went through: the model was saved before AI-NO kept this, or there is a node such as a Joiner on the way.

## Versions

Publishing makes the next numbered version, which never changes, as for subflows. It has its own copy of the trained
models, so training again, or deleting what was saved, changes nothing. The endpoint uses the new version once it is
loaded. The Endpoint page lists the versions: any of them can answer instead, at the same address and with the same key, and any
can be copied to a new flow, which is published at once with an address and a key of its own. So two versions can answer
side by side.

**Open on the canvas** goes back to a version: its nodes and its trained models take the place of what is drawn, and Undo brings
that back. The versions stay as they are, and publishing it again makes the next number.

The **Saved result** of a Trained node lists the results of this flow first, each with its versions, their score and when it was
saved, so models of the same name can be told apart. One that is only left in a version can be chosen too.

## Examples

The **Examples** tab keeps the golden set of a flow: images or rows whose right answer the user knows, and that the model
was not trained on. They come from a zip with a folder of images for each answer (at most 200), or from a CSV, TSV or Excel
file with the columns of the Request and one more with the right answer (at most 1,000). They are tried when they are added,
so an answer that the flow can never give, or a missing column, is refused with its name.

Under the score, **By right answer** shows how many are right for each answer, with the worst first, and what the flow said
instead. A table shows what it takes for what. Choosing an answer, or a number in the table, lists only those examples. If
the answers are numbers, it says how far off half of them are, and the worst.

Publishing tries the flow with them, and the version in use too, at the same moment and with the same examples. It shows
"Version 3: 46 of 50 right" next to version 2, and those that were right and are now wrong. A version that does worse gives
a warning, and the user can publish it anyway. Under the scores it lists the right answers that it now gets more or less often
than before, the largest loss first: one of them can fall while the whole score rises, which gives no warning. For numbers instead of classes, it compares how far off they are on average.
Without examples nothing changes.

The Endpoint page shows the score of every version with the examples there are now. AI-NO keeps what each version answered to
each example, so after examples are added it only tries the new ones, when the page is opened.

A model does better with examples it was trained on, so AI-NO also says how many of them those are: "160 of 200 right. It was
trained on 35 of them". Versions are compared with the examples that none of them was trained on, and the warning about a version
that does worse only counts those. For this it keeps a fingerprint of 8 bytes of each image file, or of the values of each row,
that went into a training: 6.4 MB for 800,000 images. Versions trained on the same data share them.

- An image that was changed or saved again is another one to it, even if it looks the same.
- A row is the same if all its values are, so two flowers with the same measures count as one.
- It says "Not known" for a model that was saved before AI-NO kept this, for data that a node such as a Joiner made, for images
  that did not come from files, and if the splitter has no random state. Train again, then update the flow.

An answer is kept as the user wrote it. It can be the name of a class in the Response, its name in the training data, or
its value, so naming the classes again, or training again with another order of them, does not make it wrong.

Examples also come from two other places:

- **Take from training** takes what the Train Test Splitter kept apart from the model, with its answers. It finds the rows
  again by splitting their numbers in the same way, and takes them as they were loaded, so it also works if the data was
  scaled before it was split. It refuses if it cannot be sure that the model has not seen them: there is no splitter, the
  splitter has no random state, or the workflow was trained again and the flow was not updated.
- After **Try it** on the Endpoint page, the user says which answer was right and saves what was sent. The sample of the
  flow is not offered, as it comes from the training data.

What is there already is not added twice.

## Monitoring

The **Monitoring** tab shows the last 24 hours, 7 days or 30 days: requests, what failed and why, the usual time and that of the
slowest 5%, the part that each answer has (or the average, if it is a number), how sure the model is, and the same for each version.

- Only requests of programs count, not what is tried on the page.
- Only numbers are kept, never what was sent: one row for each hour and version (`endpoint_hours`), for 90 days. The names of the
  answers are among them.
- Requests are counted in memory and written every 5 seconds, so an answer does not wait for the database. A crash loses at most those.
- Times are counted in steps of 10%, so they can be added up over hours and still give the usual and the slowest time.
- Requests that failed have no version. A wrong key counts for the endpoint with that name.

## Requests

```
POST http://127.0.0.1:8900/api/v1/predict/iris
Authorization: Bearer <key>

{"rows": [{"sepal length (cm)": 5.1, "sepal width (cm)": 3.5, "petal length (cm)": 1.4, "petal width (cm)": 0.2}]}
```

```
{"predictions": [{"value": 0, "probabilities": {"0": 0.97, "1": 0.02, "2": 0.01}}], "version": 3}
```

- Rows can also be plain lists, in the order of the columns. Data without column names only takes lists.
- `probabilities` is there if the model gives them. For a network that classifies, `value` is the class with the highest one.
- `value` is what the model gave, so a class is its number. The Response node can have a name for each class. A flow made from a
  training has those of its data: the folders of the images, or the names in a built-in dataset. If it has, an answer
  also has `name`, such as `{"value": 0, "name": "setosa"}`, so giving names does not break programs that read `value`.

**Images.** The Request takes either rows of a table or an image. An image is resized, and its values are from 0 to 1, by the
same code as in the Data Loader, so a model gets what it was trained with. A program sends one image as the whole body:

```
POST http://127.0.0.1:8900/api/v1/predict/garbage
Authorization: Bearer <key>
Content-Type: image/jpeg

<the file>
```

A form (`multipart/form-data`) works too, with one or more files. Several also go in JSON, each file in base64: `{"rows": [{"image": "..."}, {"image": "..."}]}`. As in the training, the rotation that a phone
writes in a photo is not applied. The sample of the Request is a small copy (256 pixels at most), kept in the node.

| Answer | When |
|---|---|
| 401 | The key is missing or wrong, or there is no endpoint of that name |
| 409 | The endpoint is stopped |
| 413 | More than 1,000 rows or 200 MB |
| 422 | A column is missing or unknown, or a value is not usable. It names the row and the column |
| 503 | The model is loading or could not answer in 30 seconds |

## Where it runs

One process of its own, `aino-serving`, next to the server and the training worker:

- The server process checks the key and passes the rows on. It stays free of PyTorch, as now. The serving process checks the
  rows, because it knows the columns of the version that answers.
- Models stay in memory. They are loaded when AI-NO opens, or at the first request if it comes sooner.
- It uses the CPU, so a training on the GPU is not disturbed.
- If it stops or hangs, it is started again. A training or the page is not affected. While nothing is published, there is none.
- A version that cannot be loaded leaves the one before in place.
- It is started again when PyTorch is changed in Settings.

**An endpoint answers only while AI-NO is open, and only programs on this computer.** `LocalOnlyMiddleware` refuses
everything else and stays as it is.

### On a server

A server that runs workflows can do the same with what was trained there, on its own page. The program that answers is then
a container, `serving`, with the same process for the models:

- The API has several processes, and each would hold its own copy of the models. `serving` has one, and nginx sends it all
  that is about inference.
- An endpoint answers whoever reaches the server and has its key. It does not need the page or the user's computer.
- A user can have 5 endpoints running, and each takes 8 requests at the same time. Every model has a thread of its own, so
  many requests for one do not keep the others waiting.
- All models share a process. One that hangs or crashes it interrupts the others for as long as it takes to start again.
- A server without PyTorch or a worker, such as the one on Vercel, has none of this and does not show it.

The app on the user's computer shows the flows of the server too, first in the Inference tab, and everything about them can be
done from there: they stay on the server, and the app only passes on what the page asks. A result that is on the server
becomes a flow on the server.

A model that was trained on this computer can become a flow on the server too: Create inference flow asks where to make it.
The server gets:

- a copy of the model and of the preprocessors before it. Nearest neighbors, SVC, SVR and the KNN Imputer keep rows of the
  training data in them, and the app says so before it sends them;
- the names of the columns and classes, how many rows had each answer, one row or image as the sample, and a fingerprint of
  each row that was learned from, to tell which examples the model has seen.

The data file stays here. The server does not trust the file: it takes only the kinds of models that AI-NO trains, opens them
without running code from them, checks them in a process of its own, and compares its answer to the sample with the one of the
computer. A server can refuse a model that is larger than `FILE_MAX_SIZE_MB`, 50 MB in Docker.

## Storage

- An inference flow is a project with `kind="inference"` and one workflow, as a subflow is one with `kind="subflow"`. The
  editor, undo, History, renaming and deleting are the same. The lists of projects leave it out.
- `inference_versions`: like `subflow_versions`, with the nodes. The input columns and the sample row are in its Request.
- `endpoints`: the inference flow, its name in the address (unique for the user), hash of the key, version in use, on or stopped.
- `saved_nodes` gets the preprocessors that the training data went through.
- Trained models of a version are in `_endpoints/<flow id>/<version id>/`, next to the other results.

The key is shown once, after the first Publish, and only its hash is kept; a new one can be made. The version that an endpoint
answers with cannot be deleted until it is stopped or uses another one. What is in the requests is not stored.
The flows and endpoints are not synced in phase 1. Deleting a training project leaves them working.

## Pages

- **Inference**, a third tab next to Projects and Subflows: name, version, on or stopped.
- **Its editor**: the one of a workflow, with only the nodes above, and **Try** and **Publish** instead of Run.
- **Endpoint**, a tab in that editor: the address, a form to try it, an example for Python, curl and PowerShell, new key, stop, and the versions.
  The form asks the version that answers programs, not what is on the canvas, and needs no key.

## Order of work

Each is a branch and a pull request of its own:

1. The inference flow: its kind, the three new nodes, the rules of what is allowed, and Try.
2. Create inference flow: the draft from a training workflow.
3. Publish: versions, checks, and the warning about preprocessors.
4. The serving process, keys and the address.
5. The Endpoint page, and names for the classes in the Response node.
6. Images: files in the request, resized as the Data Loader did.

## Not in phase 1

MLflow (4), LLMs and guardrails (5), models trained somewhere else, and data drift, which needs numbers about the training
data.
