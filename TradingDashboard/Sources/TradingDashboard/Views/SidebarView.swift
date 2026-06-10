import SwiftUI

struct SidebarView: View {
    @Binding var selection: DashboardSection

    var body: some View {
        List(selection: $selection) {
            ForEach(DashboardSection.allCases) { section in
                Label(section.title, systemImage: section.systemImage)
                    .tag(section)
            }
        }
        .listStyle(.sidebar)
        .navigationTitle("Robinhood Agent")
    }
}
