# Install

You need [VS Code](https://code.visualstudio.com/) 1.85 or later.

1. Install [Joint Editor from the Visual Studio Marketplace](https://marketplace.visualstudio.com/items?itemName=gramaziokohler.joint-editor), or [open it in VS Code](vscode:extension/gramaziokohler.joint-editor). You can also search for **Joint Editor** in VS Code's Extensions view, or run `code --install-extension gramaziokohler.joint-editor`.
2. Open the Command Palette and run **Joint Editor: Install Python Environment**. It needs the network and takes a few minutes, once.

The environment is Joint Editor's own. It brings a pinned `compas_timber`, and leaves your Python installations alone.

## Make your first joint

Run **Joint Editor: New Joint from Catalogue**, choose a joint to start from, and say where to put it. It opens with its steps under the 3D view.

To write the joint in Python from the start, run **Joint Editor: New Joint from Starter** instead.

## Use your own compas_timber

Set these two in VS Code's settings to run joints in an environment of yours:

``` json
{
  "jointEditor.environment": "custom",
  "jointEditor.pythonPath": "${workspaceFolder}/.venv/bin/python"
}
```

That environment also needs `joint_editor` installed. Joint Editor never installs into it.
