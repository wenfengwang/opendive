import Foundation
import Testing
@testable import OpenDiveCore

struct SessionTimingReportTests {
    @Test func interruptionStatisticsIncludeUnfinishedTurnsAndCountOnlyStrictOverruns() throws {
        var report = SessionTimingReport()
        try report.addSession("""
        {"event":"speechStarted","turn":1,"ms":0}
        {"event":"interrupted","turn":1,"ms":40}
        {"event":"playbackMuted","turn":1,"ms":300}
        {"event":"takeover","turn":1,"ms":310}
        {"event":"inputReleased","turn":1,"ms":410}
        {"event":"takeover","turn":1,"ms":500}
        {"event":"interrupted","turn":1,"ms":540}
        {"event":"inputReleased","turn":1,"ms":601}
        {"event":"speechStarted","turn":2,"ms":700}
        {"event":"playbackMuted","turn":2,"ms":1021}
        {"event":"speechEnded","turn":2,"ms":1300}
        {"event":"takeover","turn":2,"ms":1550}
        {"event":"inputReleased","turn":2,"ms":1550}
        """)
        #expect(report.turns == 1)
        #expect(report.samples(.mute).sorted() == [300, 321])
        #expect(report.samples(.release).sorted() == [0, 100, 101])
        #expect(report.description.contains("Speech onset to playback mute   median 310.5 ms   n=2   worst 321 ms   1 over 300 ms"))
        #expect(report.description.contains("Takeover to held input release   median 100.0 ms   n=3   worst 101 ms   1 over 100 ms"))
    }

    @Test func legacyEventsAndOrphansCannotInventAnInterruptionSample() throws {
        var report = SessionTimingReport()
        try report.addSession("""
        {"event":"speechStarted","turn":1,"ms":10}
        {"event":"bargeIn","turn":1,"ms":100}
        {"event":"takeover","turn":1,"ms":200}
        {"event":"interrupted","turn":1,"ms":210}
        {"event":"inputReleased","turn":2,"ms":220}
        {"event":"playbackMuted","turn":2,"ms":230}
        """)
        try report.addSession("""
        {"event":"playbackMuted","turn":1,"ms":260}
        {"event":"inputReleased","turn":1,"ms":280}
        """)
        #expect(report.samples(.mute).isEmpty)
        #expect(report.samples(.release).isEmpty)
        #expect(report.description.contains("Speech onset to playback mute   no samples"))
        #expect(report.description.contains("Takeover to held input release   no samples"))
    }

    @Test func rejectsInvalidTimestampsAndConsumesEachPairOnce() throws {
        var report = SessionTimingReport()
        try report.addSession("""
        {"event":"speechStarted","turn":1,"ms":-9223372036854775808}
        {"event":"playbackMuted","turn":1,"ms":9223372036854775807}
        {"event":"takeover","turn":1,"ms":-1}
        {"event":"inputReleased","turn":1,"ms":10}
        {"event":"speechStarted","turn":2,"ms":100}
        {"event":"playbackMuted","turn":2,"ms":90}
        {"event":"playbackMuted","turn":2,"ms":150}
        {"event":"takeover","turn":2,"ms":200}
        {"event":"inputReleased","turn":2,"ms":199}
        {"event":"inputReleased","turn":2,"ms":240}
        {"event":"takeover","turn":2,"ms":250}
        {"event":"takeover","turn":2,"ms":280}
        {"event":"inputReleased","turn":2,"ms":300}
        {"event":"inputReleased","turn":2,"ms":320}
        """)
        #expect(report.samples(.mute).isEmpty)
        #expect(report.samples(.release) == [20])
    }

    @Test func separatesEndpointAndFirstRequestFromFollowUp() throws {
        let log = """
        {"event":"speechStarted","turn":1,"ms":60}
        {"event":"speechEnded","turn":1,"ms":500}
        {"event":"vadCommitted","turn":1,"ms":1005}
        {"event":"captureStarted","turn":1,"ms":1010}
        {"event":"captureReady","turn":1,"ms":1040}
        {"event":"requestSent","turn":1,"ms":1050}
        {"event":"responseCreated","turn":1,"ms":1910}
        {"event":"firstText","turn":1,"ms":1940}
        {"event":"commandReady","turn":1,"ms":1960,"action":"point"}
        {"event":"speechReady","turn":1,"ms":2080}
        {"event":"validationStarted","turn":1,"ms":1961}
        {"event":"validationReady","turn":1,"ms":1992}
        {"event":"action","turn":1,"ms":2002,"action":"point"}
        {"event":"actionFinished","turn":1,"ms":2010,"action":"point"}
        {"event":"requestSent","turn":1,"ms":2020}
        {"event":"firstText","turn":1,"ms":2980}
        {"event":"playbackStarted","turn":1,"ms":3111}
        """
        var report = SessionTimingReport()
        try report.addSession(log)
        #expect(report.turns == 1)
        #expect(report.samples(.endpoint) == [505])
        #expect(report.samples(.capture) == [30])
        #expect(report.samples(.gateway) == [890])
        #expect(report.samples(.ready) == [20])
        #expect(report.samples(.validation) == [31])
        #expect(report.samples(.dispatch) == [1502])
        #expect(report.samples(.onset) == [1502])
    }

    @Test func excludesUnavailableDispatchFailuresAndOutOfOrderDurations() throws {
        var report = SessionTimingReport()
        try report.addSession("""
        {"event":"speechEnded","turn":1,"ms":100}
        {"event":"vadCommitted","turn":1,"ms":95}
        {"event":"requestSent","turn":1,"ms":109}
        {"event":"actionBlocked","turn":1,"ms":200,"action":"click"}
        {"event":"requestSent","turn":1,"ms":701}
        {"event":"firstText","turn":1,"ms":950}
        {"event":"speechEnded","turn":2,"ms":1000}
        {"event":"action","turn":2,"ms":1010,"action":"type"}
        {"event":"actionFailed","turn":2,"ms":1015,"action":"type"}
        {"event":"playbackStarted","turn":2,"ms":1800}
        """)
        #expect(report.turns == 2)
        #expect(report.samples(.endpoint).isEmpty)
        #expect(report.samples(.gateway).isEmpty)
        #expect(report.samples(.dispatch).isEmpty)
        #expect(report.samples(.onset) == [800])
        #expect(report.blocked == 1 && report.failed == 1)
    }

    @Test func keepsFilesIndependentAndOmitsPrivateFields() throws {
        var report = SessionTimingReport()
        for ms in [1500, 1000] {
            try report.addSession("""
            {"event":"speechEnded","turn":1,"ms":200}
            {"event":"playbackStarted","turn":1,"ms":\(ms),"action":"private user input"}
            """)
        }
        #expect(report.turns == 2)
        #expect(report.samples(.onset).sorted() == [800, 1300])
        #expect(report.description.contains("1050"))
        #expect(!report.description.contains("private user input"))
        #expect(throws: (any Error).self) { try report.addSession("not a session") }
    }
}
