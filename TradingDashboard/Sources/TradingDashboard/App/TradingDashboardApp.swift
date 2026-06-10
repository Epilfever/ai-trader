import AppKit
import SwiftUI

@main
struct TradingDashboardApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate
    @StateObject private var store = DashboardStore()

    var body: some Scene {
        WindowGroup("Robinhood Agent") {
            ContentView()
                .environmentObject(store)
                .task {
                    await store.bootstrap()
                }
                .frame(minWidth: 1020, minHeight: 700)
        }
        .commands {
            CommandMenu("Agent") {
                Button("Refresh") {
                    Task { await store.refreshAll() }
                }
                .keyboardShortcut("r")

                Button("Run Agent Cycle") {
                    Task { await store.runAgentCycle() }
                }
                .keyboardShortcut(.return, modifiers: [.command, .shift])
                .disabled(store.agentRunning || store.agentDaemonRunning || store.executionLocked)

                Button(store.agentDaemonRunning ? "Stop Autopilot" : "Start Autopilot") {
                    store.agentDaemonRunning ? store.stopAgentDaemon() : store.startAgentDaemon()
                }
                .keyboardShortcut("a", modifiers: [.command, .shift])

                Button("Kill Switch") {
                    store.killSwitch()
                }
                .keyboardShortcut("k", modifiers: [.command, .shift])
            }
        }

        MenuBarExtra("Robinhood Agent", systemImage: store.menuBarSystemImage) {
            Text(store.statusLine)
            Divider()
            Button("Refresh") {
                Task { await store.refreshAll() }
            }
            Button(store.agentDaemonRunning ? "Stop Autopilot" : "Start Autopilot") {
                store.agentDaemonRunning ? store.stopAgentDaemon() : store.startAgentDaemon()
            }
            Button("Kill Switch") {
                store.killSwitch()
            }
        }
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        NSApp.activate(ignoringOtherApps: true)
    }
}
