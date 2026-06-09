import SwiftUI

struct SettingsView: View {
    @EnvironmentObject private var store: DashboardStore
    @State private var behaviorDraft: AIBehaviorSettings = .yoloDefault

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                HeaderView(
                    title: "Settings",
                    subtitle: store.statusLine,
                    systemImage: "gearshape"
                )

                brokerCard
                readinessCard
                autonomousCard
                aiBehaviorCard
                actionsCard
            }
            .padding(18)
        }
        .background(.background)
        .onAppear {
            behaviorDraft = store.aiBehavior
        }
        .onChange(of: store.aiBehavior) { _, newValue in
            behaviorDraft = newValue
        }
        .onChange(of: store.broker) { _, _ in
            Task { await store.refreshAll() }
        }
        .onChange(of: behaviorDraft.promptPreset) { _, presetID in
            applyPreset(presetID)
        }
    }

    // MARK: - Broker

    private var brokerCard: some View {
        DashboardCard {
            VStack(alignment: .leading, spacing: 14) {
                SectionHeader(
                    title: "Broker",
                    systemImage: "building.columns",
                    subtitle: "Active broker and execution lock",
                    accent: Palette.portfolio
                ) {
                    Pill.status(
                        accepted: store.status?.brokerReady == true,
                        label: store.status?.brokerReady == true ? "Ready" : "Blocked"
                    )
                }

                Picker("Active broker", selection: $store.broker) {
                    Text("Simulated").tag("simulated")
                    Text("Alpaca Paper").tag("alpaca")
                }
                .pickerStyle(.segmented)
                .labelsHidden()

                Toggle("Execution locked", isOn: $store.executionLocked)

                Text("The dashboard does not unlock live trading; use the CLI live gates for real-money execution.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    // MARK: - Readiness

    private var readinessCard: some View {
        let brokerReady = store.status?.brokerReady == true
        let opencodeReady = store.status?.opencodeReady == true
        let modelAvailable = store.status?.opencodeModelAvailable != false
        let lastUsedModel = store.status?.opencodeLastUsedModel ?? store.latestAIReport?.aiTelemetry?.model ?? "n/a"

        return DashboardCard {
            VStack(alignment: .leading, spacing: 14) {
                SectionHeader(
                    title: "Readiness",
                    systemImage: "checkmark.shield",
                    subtitle: "Broker + AI runtime status",
                    accent: Palette.positive
                )

                VStack(spacing: 10) {
                    SettingsRow(label: "Broker", systemImage: "building.columns", accent: Palette.portfolio) {
                        Pill.status(accepted: brokerReady, label: brokerReady ? "Ready" : "Blocked")
                    }
                    Divider().opacity(0.4)
                    SettingsRow(label: "OpenCode", systemImage: "cpu", accent: Palette.qqq) {
                        Pill.status(accepted: opencodeReady, label: opencodeReady ? "Ready" : "Blocked")
                    }
                    Divider().opacity(0.4)
                    SettingsRow(
                        label: "OpenCode model",
                        systemImage: "brain.head.profile",
                        accent: Palette.qqq,
                        value: store.status?.opencodeModel ?? "n/a"
                    )
                    Divider().opacity(0.4)
                    SettingsRow(label: "Model available", systemImage: "wand.and.stars", accent: Palette.qqq) {
                        Pill.status(accepted: modelAvailable, label: modelAvailable ? "Available" : "Missing")
                    }
                    Divider().opacity(0.4)
                    SettingsRow(
                        label: "Last used model",
                        systemImage: "clock.arrow.circlepath",
                        accent: Palette.spy,
                        value: lastUsedModel
                    )
                    Divider().opacity(0.4)
                    SettingsRow(
                        label: "Reasoning effort",
                        systemImage: "slider.horizontal.3",
                        accent: Palette.spy,
                        value: store.status?.opencodeVariant ?? "n/a"
                    )
                }
            }
        }
    }

    // MARK: - Autonomous Mode

    private var autonomousCard: some View {
        DashboardCard {
            VStack(alignment: .leading, spacing: 14) {
                SectionHeader(
                    title: "Autonomous Mode",
                    systemImage: "bolt.badge.automatic",
                    subtitle: store.autonomousMode == "smart" ? "Smart cadence" : "Fixed interval",
                    accent: Palette.spy
                ) {
                    Pill(
                        text: store.daemonRunning ? "Running" : "Stopped",
                        color: store.daemonRunning ? Palette.positive : .secondary,
                        systemImage: store.daemonRunning ? "bolt.circle" : "pause.circle"
                    )
                }

                Picker("Mode", selection: $store.autonomousMode) {
                    Text("Smart Auto").tag("smart")
                    Text("Fixed Interval").tag("fixed")
                }
                .pickerStyle(.segmented)
                .labelsHidden()

                if store.autonomousMode == "fixed" {
                    Stepper(
                        "Run every \(store.intervalLabel)",
                        value: $store.autonomousIntervalSeconds,
                        in: 30...86_400,
                        step: 30
                    )
                } else {
                    VStack(spacing: 10) {
                        SettingsRow(
                            label: "Cadence",
                            systemImage: "timer",
                            accent: Palette.spy,
                            value: "\(store.minCycleMinutes)-\(store.maxCycleMinutes)m adaptive"
                        )
                        Divider().opacity(0.4)
                        SettingsRow(
                            label: "Last decision",
                            systemImage: "text.bubble",
                            accent: Palette.spy,
                            value: store.schedulerReason ?? "Waiting for scheduler"
                        )
                        Divider().opacity(0.4)
                        SettingsRow(
                            label: "Next check",
                            systemImage: "calendar.badge.clock",
                            accent: Palette.spy,
                            value: store.schedulerNextCheckAt ?? "n/a"
                        )
                    }

                    DisclosureGroup("Advanced Smart Auto") {
                        VStack(alignment: .leading, spacing: 8) {
                            Stepper("Open delay \(store.openDelayMinutes)m", value: $store.openDelayMinutes, in: 0...60)
                            Stepper("Minimum cycle \(store.minCycleMinutes)m", value: $store.minCycleMinutes, in: 1...60)
                            Stepper("Maximum cycle \(store.maxCycleMinutes)m", value: $store.maxCycleMinutes, in: 5...180)
                            Stepper("Midday throttle \(store.middayMinCycleMinutes)m", value: $store.middayMinCycleMinutes, in: 5...180)
                            TextField("Close cutoff", text: $store.closingNewRiskCutoff)
                                .textFieldStyle(.roundedBorder)
                            Stepper("Error cooldown \(store.errorCooldownMinutes)m", value: $store.errorCooldownMinutes, in: 1...60)
                            Stepper("Rejection cooldown \(store.rejectionCooldownMinutes)m", value: $store.rejectionCooldownMinutes, in: 1...120)
                            Picker("Trigger sensitivity", selection: $store.triggerSensitivity) {
                                Text("Aggressive").tag("aggressive")
                                Text("Balanced").tag("balanced")
                                Text("Conservative").tag("conservative")
                            }
                        }
                        .padding(.top, 6)
                    }
                    .font(.subheadline)
                }

                Toggle("Auto-start when app opens", isOn: $store.autoStartAutonomous)

                ActionButton(
                    title: store.daemonRunning ? "Stop Autonomous" : "Start Autonomous",
                    systemImage: store.daemonRunning ? "stop.fill" : "bolt.circle",
                    tint: store.daemonRunning ? Palette.negative : Palette.positive,
                    disabled: store.executionLocked && !store.daemonRunning
                ) {
                    store.daemonRunning ? store.stopDaemon() : store.startAutonomousMode()
                }

                Text("Smart Auto runs AI paper execution around market windows, trigger scores, and cooldowns. The dashboard does not pass live-trading acknowledgements.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    // MARK: - AI Behavior

    private var aiBehaviorCard: some View {
        DashboardCard {
            VStack(alignment: .leading, spacing: 14) {
                SectionHeader(
                    title: "AI Behavior",
                    systemImage: "brain.head.profile",
                    subtitle: "Mandate for the next dry or paper cycle",
                    accent: Palette.qqq
                )

                VStack(alignment: .leading, spacing: 12) {
                    labeledField("System prompt preset") {
                        Picker("System prompt", selection: $behaviorDraft.promptPreset) {
                            ForEach(AIBehaviorPreset.presets) { preset in
                                Text(preset.name).tag(preset.id)
                            }
                        }
                        .labelsHidden()
                    }

                    labeledField("System prompt") {
                        styledEditor(text: $behaviorDraft.systemPrompt, minHeight: 116)
                    }

                    labeledField("Goal") {
                        TextField("Goal", text: $behaviorDraft.goal, axis: .vertical)
                            .textFieldStyle(.roundedBorder)
                            .lineLimit(2...4)
                    }

                    HStack(spacing: 12) {
                        labeledField("Trading style") {
                            TextField("Trading style", text: $behaviorDraft.style)
                                .textFieldStyle(.roundedBorder)
                        }
                        labeledField("Time horizon") {
                            TextField("Time horizon", text: $behaviorDraft.timeHorizon)
                                .textFieldStyle(.roundedBorder)
                        }
                    }

                    labeledField("Benchmark goal") {
                        TextField("Benchmark goal", text: $behaviorDraft.benchmarkGoal, axis: .vertical)
                            .textFieldStyle(.roundedBorder)
                            .lineLimit(2...3)
                    }

                    VStack(alignment: .leading, spacing: 6) {
                        Toggle("Prefer options", isOn: $behaviorDraft.preferOptions)
                        Toggle("Prefer 0DTE", isOn: $behaviorDraft.prefer0DTE)
                        Toggle("Allow contrarian trades", isOn: $behaviorDraft.allowContrarian)
                    }

                    labeledField("Custom instructions") {
                        styledEditor(text: $behaviorDraft.customInstructions, minHeight: 86)
                    }
                }

                HStack(spacing: 10) {
                    ActionButton(
                        title: "YOLO Default",
                        systemImage: "arrow.counterclockwise",
                        tint: .secondary,
                        disabled: false
                    ) {
                        applyPreset("yolo_speculator")
                    }
                    ActionButton(
                        title: "Gambling",
                        systemImage: "flame",
                        tint: .secondary,
                        disabled: false
                    ) {
                        applyPreset("paper_gambling")
                    }
                    Spacer()
                    ActionButton(
                        title: "Save Behavior",
                        systemImage: "checkmark.circle",
                        tint: Palette.qqq,
                        disabled: store.isBusy
                    ) {
                        Task { await store.saveAIBehavior(behaviorDraft) }
                    }
                    .frame(maxWidth: 220)
                }

                Text("These settings change the AI mandate for the next dry run or paper execution. There is no hard max-trades cap; broker, paper-only, and risk validation still run underneath.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    // MARK: - Actions

    private var actionsCard: some View {
        DashboardCard {
            VStack(alignment: .leading, spacing: 14) {
                SectionHeader(
                    title: "Actions",
                    systemImage: "wrench.and.screwdriver",
                    subtitle: "Diagnostics and safety switches",
                    accent: Palette.negative
                )

                LazyVGrid(
                    columns: Array(repeating: GridItem(.flexible(), spacing: 12), count: 2),
                    spacing: 12
                ) {
                    ActionButton(
                        title: "Test Readiness",
                        systemImage: "checkmark.shield",
                        tint: Palette.portfolio,
                        disabled: store.isBusy
                    ) {
                        Task { await store.refreshAll() }
                    }
                    ActionButton(
                        title: "Kill Switch",
                        systemImage: "lock.fill",
                        tint: Palette.negative,
                        disabled: false
                    ) {
                        store.killSwitch()
                    }
                }
            }
        }
    }

    // MARK: - Helpers

    private func labeledField<Content: View>(_ title: String, @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title.uppercased())
                .font(.caption2.weight(.semibold))
                .tracking(0.5)
                .foregroundStyle(.secondary)
            content()
        }
    }

    private func styledEditor(text: Binding<String>, minHeight: CGFloat) -> some View {
        TextEditor(text: text)
            .font(.body)
            .scrollContentBackground(.hidden)
            .padding(8)
            .frame(minHeight: minHeight)
            .background(.background.tertiary, in: RoundedRectangle(cornerRadius: 8))
            .overlay(
                RoundedRectangle(cornerRadius: 8)
                    .strokeBorder(.separator.opacity(0.5), lineWidth: 1)
            )
    }

    private func applyPreset(_ presetID: String) {
        guard let preset = AIBehaviorPreset.presets.first(where: { $0.id == presetID }) else {
            return
        }
        behaviorDraft = preset.settings
    }
}
