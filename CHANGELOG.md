# What is new

The part about a version is shown to users when AI-NO offers it, so write it for them.

## 0.17.1

The canvas is easy to read again, and the new look has less in the way.

- Blocks show their inputs, outputs and results however far you zoom out, and a project opens with all of its blocks in view. On a phone a large project still opens on one block
- Workflow tabs work like the tabs of a browser: the plus is right after the last one, and the menu of a tab opens under it. Scroll the wheel over them when there are many
- Home has a new picture and is shorter. What it explained is in the Guide
- The light beside your account is now clearly green when your projects are synced, and an amber ring while something is being sent or the server cannot be reached
- The button that collapses the side bar is at its top, beside the logo
- The Connect ports button, the All list of workflows and the Local label are gone

## 0.17.0

A new look that is easier to find your way in, and AI-NO in Arabic.

- Use AI-NO in Arabic or English. The language button is in the side bar, and in More on a phone. Arabic reads from right to left, and the names of the nodes are translated too. Some messages about errors are still in English
- A Home page shows what AI-NO does and brings you back to your last projects. Projects now have a page of their own, and a Guide explains the first steps
- Everything is in one side bar, or in a bar at the bottom of a phone, with icons on the buttons
- Atelier is a new, calmer theme. Choose it, or light and dark, from Appearance in the side bar. The themes you know are still there
- On a phone the panels of the editor no longer cover the canvas
- AI-NO saves your last change before it runs or publishes, and stops if it could not
- Errors, waiting and empty pages say what happens and what to do next

## 0.16.0

Let programs on other computers ask a model that runs on yours, for a test or a demo.

- Turn on Public address on the Endpoint tab of an inference flow, and copy the address. It works with the same key, and the examples for Python, curl and PowerShell use it while it is on
- It uses ngrok, with a free account of your own. AI-NO asks for its token the first time, and keeps it on this computer only
- Only predictions of the flows you choose are public, never your projects or AI-NO itself. Requests and answers pass through ngrok
- It turns off by itself after 8 hours, when you stop the endpoint and when AI-NO closes
- A flow can get about 60 requests a minute this way, of 10 MB at most
- Your own server with Docker can have a public address too: the readme says how

## 0.15.1

Small fixes to the charts of a training.

- A very small loss was rounded until it looked as if the network had stopped learning. It now keeps its digits. A network trained before shows them after you train it again
- The scores on the rows kept aside are now called Validation everywhere

## 0.15.0

Watch your neural network learn.

- Select a network that is training to see its loss and its other scores, such as accuracy, drawn epoch by epoch. If some rows are kept aside to check it, they have a line of their own. The charts stay with the result
- The table of a training longer than 50 epochs numbered them wrong. It now shows some from the whole training, with their real numbers

## 0.14.0

Put your models on your server, where they answer programs even while AI-NO is closed on your computer.

- This needs a server that can run workflows, such as your own with Docker. The free demo server can't do it
- Create inference flow asks where to make it: on the server or on this computer. A model you trained here can go to the server too, and you can update a flow there with it
- The server gets a copy of the model, the names of the columns and classes, how often each answer was in the data, one row or image as a sample, and fingerprints of the rows it learned from. Your data file stays here. A few models, such as KNN and SVC, keep rows of the training data in them, and AI-NO tells you before it sends one
- The server takes only the kinds of models that AI-NO trains, and checks that a model gives the same answer there as on your computer
- Inference shows the flows on your server first, then those on this computer. You edit, publish, try and monitor both in the same way
- Settings lets you choose if your runs on the server use its GPU or its CPU
- On a server with several workers, a run no longer waits behind a long one while another worker is free

## 0.13.0

See if your endpoint answers like the data it was trained on, look at your tables before you train, and delete things faster.

- Monitoring shows how often each answer was in the training data, next to how often your endpoint gives it now. It tells you when they are far apart: programs may send something else than the model learned
- For models saved before this version it can't compare them. Train again, update the flow and publish to see it
- Monitoring is easier to read: the charts are side by side, and the slowest answers show over time too
- View table, on a Data Loader with a CSV, TSV or Excel file, shows its rows, how the values of each column are spread and how many are missing, even before the first run
- To delete a file, saved result, subflow or trained model, drag it from the left panel to the bin that appears there. It asks first, and says what uses it. Delete is in the menu of each too
- Projects, Subflows and Inference can be shown as cards or as a list, and fit the screen of a phone

## 0.12.0

See which classes your model gets wrong, not only its score, and look at your images before you train.

- The Model Evaluator shows how many of each class are right, with the weakest first, and what the others were taken for. For a result you already have, select the Evaluator and press Run from here
- Examples shows the same for your endpoint. Choose an answer, or a number in the table, to see only those examples. For numbers, it says how far off the answers are
- Publish lists what changed for each answer since the version in use, such as 20 of 40 right, was 35. One answer can get worse while the whole score gets better
- View images, on a Data Loader with a folder or zip of images, shows how many images each class has and lets you look through them, even before the first run. It also shows files that can't be read, and says when images are in no folder

## 0.11.0

Compare the versions of your endpoint fairly, go back to any of them, and wait less when you publish.

- Every version shows how many of your examples it gets right. When you add or remove examples, the scores follow
- Each version also says how many of those examples it was trained on. Publish compares versions with the examples that none of them is known to have learned from, so a model gets no credit for answers it has already seen
- For models trained before this version it says "Not known". Train again, update the flow and publish to know. Delete the images that Take from training added before, and take them again
- Open on the canvas, next to a version, brings back its nodes and trained models. You can undo it, and programs notice nothing until you publish
- When you choose a saved result for a Trained node, the list says which versions use it and when it was saved
- Creating, updating and publishing a flow with a neural network is faster in the installed app
- When X and y do not belong together, the message says so clearly. The text of the Publish button is easy to read again
- History keeps the last 50 runs of each workflow and shows them all. Older runs are deleted when the next one ends; your results and saved versions stay

## 0.10.0

Know if a new version is better before programs use it, and see how your endpoint is doing.

- Examples, a new tab of an inference flow, keeps images or rows whose right answer you know. Add them from a zip with a folder for each answer, or from a CSV or Excel file
- Take from training adds the part that the Train Test Splitter kept apart, which the model has not seen
- After Try it, say which answer was right and press Save as example
- Publish tries the new version and the one in use with the same examples, and shows how many each gets right. It warns you if the new one does worse, and you can still publish it
- Monitoring, another new tab, shows the last 24 hours, 7 days or 30 days: how many requests came, what failed and why, how fast the answers were, what they were and how sure the model was
- It also compares the versions, and marks when a new one began to answer
- Monitoring keeps only numbers and the names of the answers, for 90 days, on this computer. It never keeps what programs send

## 0.9.0

A bell on every page tells you how your runs are going, in all your projects.

- The bell lists what is running now, with its progress and time, and how the latest runs ended: their scores, or what failed and why
- Each run says if it was on this computer or on the server. Click it to open its workflow there
- When a run ends while you are on another page, a short message says so, if it took ten seconds or more or if it failed
- Runs from before this version show Done without their scores
- Trying an inference flow is not listed

## 0.8.0

See how far a training is and how long everything takes, and choose which version of an inference flow answers.

- A neural network that is training shows a progress bar and its epoch. Select it to see the loss and accuracy so far, and about how long is left
- Every node shows how long its result took, and the time of the whole run is at the top and in History. Results you already have show no time until they are computed again
- The Endpoint tab lists the versions you published. Use this version lets an earlier one answer again, at the same address and with the same key
- Copy to a new flow gives a version its own address and key, so two versions can answer at the same time
- Fixed images sent as form-data, as Postman and web forms do. A request that is wrong now says why
- Fixed updating an inference flow after training with another image size or other columns: the Request changes too

## 0.7.1

Endpoints answer with the names of your classes.

- An answer says "glass" next to 0 without typing the names: they come from the folders of your images, or from the built-in dataset. You can still change them in the Response
- For an inference flow you already have: choose Create inference flow in its project, update that flow, then Publish. You don't need to train again, and its address and key stay the same
- Names you typed stay when you update a flow, unless the number now stands for another class
- The button to choose a file follows your theme

## 0.7.0

Use what you trained: other programs send data to your model and get its answer.

- Inference, a new tab next to Projects and Subflows, holds flows that only answer and never train. Create inference flow, on a node that trained a model or predicts, makes one with only the steps a request needs and copies of what was trained
- Try answers a sample first. Publish then keeps the flow as a numbered version, and warns you if it prepares the data in another way than the training did
- A published flow has an address and a key. Programs on this computer can ask it while AI-NO is open, and a training that is running does not hold it up
- The Endpoint tab lets you try it, stop it, rename it or make a new key, and has examples for Python, curl and PowerShell
- A request can be rows of a table or an image. Images are resized as they were in the training
- Give the classes names in the Response, and an answer says "setosa" next to 0
- Training again or deleting the project changes nothing for programs until you publish again
- Inference flows stay on this computer for now: they are not synced

## 0.6.1

Saving networks works in the installed app, and you can update while you work offline.

- Fixed saving or downloading a neural network, which said that its result cannot be read. It takes some seconds, and you can see that it is still working
- Fixed a file you upload in a Data Loader showing as missing when its name has spaces or dashes
- A Data Loader opens the zip file with X and y that you downloaded from another Data Loader
- The result of a Model Evaluator is downloaded as a .json file, which any text editor opens
- A model, network or preprocessor that is not trained yet says which node to use first. A network loaded from a file gave random predictions before
- Check for updates in Settings, About works while you work offline. It only downloads the update: nothing is synced
- Save result says what is saved: what the node gave in its last run, not the node itself

## 0.6.0

Finished examples to start from, and simpler Saver and Loader nodes.

- Examples on the projects page opens a finished project: Iris flowers, Fashion-MNIST or Garbage classification with your own images
- Fashion-MNIST is also a built-in dataset in Data Loader: 2000 small photos of ten kinds of clothes
- A Saver has one input that takes anything, data or a model
- A Loader shows by itself whether it gives data or a node, also for a file you pick with Browse. If you choose something else, only the cables that no longer fit are removed, and you can undo it
- Your workflows, subflows and History are converted by themselves. If you sync, update AI-NO on all your computers, as earlier versions can't use the new Saver and Loader
- A Loader says so when a zip file is a dataset of images, which belongs in a Data Loader
- Fixed deleting a project or workflow right after opening the page, which said that it was still looking for what is saved

## 0.5.0

Keep, download and load all the outputs of a node.

- Download the result of any node that has run: one output, or all of them in a zip file
- Save result can keep all outputs of a node together. Load them again and you get the same outputs as the node had, without running it
- Browse in a Loader also opens a zip file of outputs that you downloaded with this version or later
- Node Saver and Node Loader are now called Saver and Loader. Nodes already in your workflows keep their name
- The header has two rows: the project, syncing and your account on top, and the workflows with undo, History and Run under them
- Choose colours for more parts of the page in Personalization: the workflow bar, side panels, canvas, nodes and the done signal
- Run a workflow on the server instead of this computer, from the menu next to Run, if your server runs workflows

## 0.4.1

Clearer syncing when you use more than one account.

- A project that was synced with another account says so, instead of "Can't be synced", and you can sync a copy of it with the account you use now
- Starting to sync a project while you work offline now says to go online first
- Fixed copies of subflows with several versions: each version keeps its own settings
- Exported project files have a new format, so files exported by earlier versions can't be imported

## 0.4.0

Work offline when you want to.

- Work offline, in the menu under your name and in Settings, Sync, stops syncing and looking for updates until you choose Go online. Your projects, runs and other settings work as always
- What you changed meanwhile is synced when you go online. If a project was changed in two places, you choose which one to keep
- AI-NO asks the server less when you are not using it: after a minute without a touch it asks less often, after five minutes not at all, and it catches up as soon as you come back

## 0.3.2

Neural networks on an NVIDIA GPU work in the installed app.

- Fixed runs with convolution layers that ended with "The worker process stopped unexpectedly" on the GPU
- The download of PyTorch goes on where it stopped after closing or updating AI-NO, or when the connection breaks
- The progress is that of the whole download, and no longer starts over with each file

## 0.3.1

- Fixed GPU PyTorch startup in the installed Windows app
- Clarified PyTorch installation progress and free-space requirements

## 0.3.0

Sync many projects more efficiently.

- Sync can send several projects together, making a large sync faster
- The server reuses saved project fingerprints when a project has not changed
- Sync shows progress while projects are still arriving from the server

## 0.2.0

Your projects on every computer, and in the browser.

- Sign in or create an account from Guest in the header. AI-NO still works without one
- Choose Sync... in the menu of a project to keep it the same on all your computers and at https://ai-no-blue.vercel.app. Results, models and data files stay on your computer
- Or let Settings, Sync do that for every new project, or for all that are on this computer
- Changes from another computer show within seconds, with no need to reload
- If a project was changed in two places at once, AI-NO asks which one to keep, or keeps both
- On the website you can build and edit workflows; running them is only on your computer for now
- Forgot your password? The question you choose when you sign up lets you set a new one
- Your name, password and recovery question can be changed in Settings

Your projects are kept when you update.

## 0.1.0

The first version of AI-NO for Windows.

- Build machine learning workflows by connecting nodes, with nothing to program
- Everything runs on your own computer, without an account
- Networks can train on an NVIDIA graphics card
- AI-NO finds new versions by itself, and installs them after a click
