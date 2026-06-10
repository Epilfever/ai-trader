import SwiftUI

struct ContentView: View {
    @EnvironmentObject private var store: DashboardStore
    @SceneStorage("selectedSection") private var selectedSection: DashboardSection = .agent

    var body: some View {
        NavigationSplitView {
            SidebarView(selection: $selectedSection)
                .navigationSplitViewColumnWidth(min: 190, ideal: 220, max: 280)
        } detail: {
            VStack(spacing: 0) {
                ModeBanner(mode: store.tradingMode, locked: store.executionLocked)
                DetailRouter(section: selectedSection)
            }
            .toolbar {
                ToolbarItemGroup {
                    Button {
                        Task { await store.refreshAll() }
                    } label: {
                        Label("Refresh", systemImage: "arrow.clockwise")
                    }
                    .disabled(store.isBusy)

                    Button {
                        store.killSwitch()
                    } label: {
                        Label("Kill Switch", systemImage: "lock.fill")
                    }
                    .tint(.red)
                }
            }
        }
    }
}

struct DetailRouter: View {
    var section: DashboardSection

    var body: some View {
        switch section {
        case .agent:
            AgentView()
        case .portfolio:
            PortfolioView()
        case .performance:
            PerformanceView()
        case .settings:
            SettingsView()
        }
    }
}
