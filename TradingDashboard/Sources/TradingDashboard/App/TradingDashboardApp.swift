import AppKit
import SwiftUI

@main
struct TradingDashboardApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate
    @StateObject private var store = DashboardStore()

    var body: some Scene {
        WindowGroup("AI Trading Dashboard") {
            ContentView()
                .environmentObject(store)
                .task {
                    await store.bootstrap()
                }
                .frame(minWidth: 1120, minHeight: 720)
        }
        .commands {
            CommandMenu("Tradebot") {
                Button("Refresh Status") {
                    Task { await store.refreshAll() }
                }
                .keyboardShortcut("r")

                Button("Dry Run Cycle") {
                    Task { await store.runDryCycle() }
                }
                .keyboardShortcut("d")

                Button("Run Backtest") {
                    Task { await store.runBacktest() }
                }
                .keyboardShortcut("b")

                Button(store.daemonRunning ? "Stop Autonomous Mode" : "Start Autonomous Mode") {
                    store.daemonRunning ? store.stopDaemon() : store.startAutonomousMode()
                }
                .keyboardShortcut("a", modifiers: [.command, .shift])

                Button("Kill Switch") {
                    store.killSwitch()
                }
                .keyboardShortcut("k", modifiers: [.command, .shift])
            }
        }

        Settings {
            SettingsView()
                .environmentObject(store)
                .frame(minWidth: 720, minHeight: 760)
        }

        MenuBarExtra("Tradebot", systemImage: store.menuBarSystemImage) {
            Text(store.statusLine)
            Divider()
            Button("Refresh") {
                Task { await store.refreshAll() }
            }
            Button(store.daemonRunning ? "Stop Autonomous" : "Start Autonomous") {
                store.daemonRunning ? store.stopDaemon() : store.startAutonomousMode()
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
