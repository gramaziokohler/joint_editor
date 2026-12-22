# Install

You need [VS Code](https://code.visualstudio.com/) 1.85 or later.

1. Download the `.vsix` file from the latest [release](https://github.com/gramaziokohler/joint_editor/releases).
2. In VS Code, open the Command Palette and run **Extensions: Install from VSIX…**. Pick the file you downloaded.
3. Run **Joint Editor: Install Its Python Environment**. It needs the network and takes a few minutes, once.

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
