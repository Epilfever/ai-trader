.PHONY: app app-user app-dev uninstall test

# Install a release build to /Applications as "AI Trading Dashboard.app".
app:
	@./script/install_app.sh

# Install to ~/Applications instead of /Applications (no sudo needed for that
# directory if it doesn't already exist, and keeps the app per-user).
app-user:
	@./script/install_app.sh --user

# Quick dev rebuild into ./dist and launch (uses the existing script).
app-dev:
	@./script/build_and_run.sh

# Remove the installed app from both possible locations.
uninstall:
	@rm -rf "/Applications/AI Trading Dashboard.app" "$$HOME/Applications/AI Trading Dashboard.app"
	@echo "Removed AI Trading Dashboard.app"

test:
	@swift test
