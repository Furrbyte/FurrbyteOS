var allPanels = panels();
for (var i = 0; i < allPanels.length; i++) {
    var panel = allPanels[i];
    var ids = panel.widgetIds;
    for (var j = 0; j < ids.length; j++) {
        var widget = panel.widgetById(ids[j]);
        if (widget && (widget.type === "org.kde.plasma.icontasks" || widget.type === "org.kde.plasma.taskmanager")) {
            widget.currentConfigGroup = ["General"];
            widget.writeConfig("launchers", [
                "applications:systemsettings.desktop",
                "applications:org.furrbyte.pkg.desktop",
                "preferred://filemanager",
                "preferred://browser"
            ]);
            widget.reloadConfig();
        }
    }
}
