import SwiftUI

struct OpenAIVoiceSettingsView: View {
    @State private var preferences = OpenAIVoicePreferences.load()
    @State private var saved = false
    @State private var saveFailed = false

    var body: some View {
        Section {
            Picker("Model", selection: $preferences.model) {
                ForEach(OpenAIVoicePreferences.models, id: \.id) { model in
                    Text(model.title).tag(model.id)
                }
            }
            Picker("Voice", selection: $preferences.voice) {
                ForEach(OpenAIVoicePreferences.voices, id: \.self) { voice in
                    Text(voice).tag(voice)
                }
            }
            SecureField("OpenAI API key (optional)", text: $preferences.apiKey)
                .textFieldStyle(.roundedBorder)
            HStack {
                Button("Save Voice Settings") {
                    saved = OpenAIVoicePreferences.save(preferences)
                    saveFailed = !saved
                }
                if saved && !saveFailed {
                    Text("Saved").foregroundStyle(.secondary)
                }
                if saveFailed {
                    Text("Could not save").foregroundStyle(.red)
                }
                Spacer()
            }
        } header: {
            Text("OpenAI voice")
        } footer: {
            Text("Spoken replies use OpenAI Realtime voice. With no API key, OpenDive uses your ChatGPT account. The voice is AI-generated.")
                .fixedSize(horizontal: false, vertical: true)
        }
        .onAppear {
            preferences = OpenAIVoicePreferences.load()
            saved = false
            saveFailed = false
        }
    }
}
