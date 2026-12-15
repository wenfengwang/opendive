import Foundation
import Testing
@testable import OpenDiveCore

struct SessionTimingReportTests {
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
