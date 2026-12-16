import OpenDiveCore
import SwiftUI

struct LiveSessionSettingsView: View {
    @State private var preferences = LiveSessionPreferences.load()
    @State private var saveFailed = false

    var body: some View {
        Section {
            Picker("Speaking", selection: $preferences.speakingMode) {
                Text("Proactive").tag(LiveSpeakingMode.proactive)
                Text("Silent").tag(LiveSpeakingMode.silent)
            }
            .onChange(of: preferences.speakingMode) {
                saveFailed = !LiveSessionPreferences.save(preferences)
            }
            Toggle("Save session records", isOn: $preferences.recordsSessions)
                .onChange(of: preferences.recordsSessions) {
                    saveFailed = !LiveSessionPreferences.save(preferences)
                }
            Picker("Confirmations", selection: .constant(preferences.confirmationMode)) {
                Text("Always approve").tag(LiveConfirmationMode.autoApprove)
                Text("Ask first").tag(LiveConfirmationMode.ask)
            }
            .disabled(true)
            if saveFailed {
                Text("Could not save the setting.").foregroundStyle(.red)
            }
        } header: {
            Text("Live session")
        } footer: {
            Text("Proactive reads replies aloud and says when a task starts and ends. Silent shows replies on screen without speaking. Session records keep a timeline of what was said, shown and done on this Mac for 7 days, with recordings of what you said, their transcripts from OpenAI and pictures of the screen. When off, only timings and states are kept. Changes apply to the next session. Confirmations are always approved for now and can't be changed yet.")
                .fixedSize(horizontal: false, vertical: true)
        }
        .onAppear {
            preferences = LiveSessionPreferences.load()
            saveFailed = false
        }
    }
}
