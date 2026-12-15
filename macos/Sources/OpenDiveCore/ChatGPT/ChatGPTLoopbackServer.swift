import Darwin
import Foundation

struct ChatGPTCallback: Sendable, Equatable {
    var code: String?
    var error: String?
    var errorDescription: String?
    var duplicateCode: Bool
}

final class ChatGPTLoopbackServer: @unchecked Sendable {
    let port: UInt16
    var redirectURI: String { "http://127.0.0.1:\(port)\(ChatGPTAuthConfiguration.callbackPath)" }

    private let expectedState: String
    private static let onboardingStateSuffix = ".onboarding_entrypoint=life_sciences"
    private let queue = DispatchQueue(label: "ai.opendive.chatgpt-callback", qos: .userInitiated)
    private let lock = NSLock()
    private var listenerFD: Int32
    private var continuation: CheckedContinuation<ChatGPTCallback, Error>?
    private var pendingResult: Result<ChatGPTCallback, Error>?
    private var settled = false
    private var listenerClosed = false

    init(port: UInt16, expectedState: String) throws {
        self.expectedState = expectedState
        let fd = socket(AF_INET, SOCK_STREAM, 0)
        guard fd >= 0 else {
            throw ChatGPTAuthError(code: .callbackPortUnavailable, message: "The local sign-in listener could not be started.")
        }
        var yes: Int32 = 1
        setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &yes, socklen_t(MemoryLayout<Int32>.size))
        setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &yes, socklen_t(MemoryLayout<Int32>.size))
        var address = sockaddr_in()
        address.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        address.sin_family = sa_family_t(AF_INET)
        address.sin_port = port.bigEndian
        address.sin_addr = in_addr(s_addr: UInt32(INADDR_LOOPBACK).bigEndian)
        let bound = withUnsafePointer(to: &address) { pointer in
            pointer.withMemoryRebound(to: sockaddr.self, capacity: 1) { sockaddrPointer in
                bind(fd, sockaddrPointer, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        guard bound == 0, listen(fd, 4) == 0 else {
            close(fd)
            throw ChatGPTAuthError(code: .callbackPortUnavailable, message: "The local sign-in port is unavailable. Close another copy of the app or choose a different redirect port.")
        }
        var actual = sockaddr_in()
        var length = socklen_t(MemoryLayout<sockaddr_in>.size)
        let named = withUnsafeMutablePointer(to: &actual) { pointer in
            pointer.withMemoryRebound(to: sockaddr.self, capacity: 1) { sockaddrPointer in
                getsockname(fd, sockaddrPointer, &length)
            }
        }
        guard named == 0, actual.sin_family == sa_family_t(AF_INET), actual.sin_port != 0 else {
            close(fd)
            throw ChatGPTAuthError(code: .callbackPortUnavailable, message: "The local sign-in listener could not be started.")
        }
        self.listenerFD = fd
        self.port = UInt16(bigEndian: actual.sin_port)
        queue.async { [weak self] in self?.acceptLoop() }
    }

    deinit {
        closeListener()
    }

    func wait() async throws -> ChatGPTCallback {
        try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { continuation in
                lock.lock()
                if let result = pendingResult {
                    pendingResult = nil
                    lock.unlock()
                    continuation.resume(with: result)
                } else if settled {
                    lock.unlock()
                    continuation.resume(throwing: ChatGPTAuthError(code: .cancelled, message: "Sign-in was cancelled."))
                } else {
                    self.continuation = continuation
                    lock.unlock()
                }
            }
        } onCancel: {
            self.cancel()
        }
    }

    func cancel() {
        finish(.failure(ChatGPTAuthError(code: .cancelled, message: "Sign-in was cancelled.")))
    }

    private func finish(_ result: Result<ChatGPTCallback, Error>) {
        lock.lock()
        if settled {
            lock.unlock()
            return
        }
        settled = true
        let callback = continuation
        continuation = nil
        if callback == nil {
            pendingResult = result
        }
        lock.unlock()
        closeListener()
        callback?.resume(with: result)
    }

    private func closeListener() {
        lock.lock()
        if listenerClosed || listenerFD < 0 {
            lock.unlock()
            return
        }
        let fd = listenerFD
        listenerFD = -1
        listenerClosed = true
        lock.unlock()
        shutdown(fd, SHUT_RDWR)
        close(fd)
    }

    private func acceptLoop() {
        while true {
            lock.lock()
            let fd = listenerFD
            let done = settled || listenerClosed
            lock.unlock()
            if done || fd < 0 { return }
            let client = accept(fd, nil, nil)
            if client < 0 {
                if errno == EINTR { continue }
                return
            }
            handle(client: client)
            lock.lock()
            let finished = settled
            lock.unlock()
            if finished { return }
        }
    }

    private func handle(client: Int32) {
        defer { close(client) }
        var timeout = timeval(tv_sec: 10, tv_usec: 0)
        setsockopt(client, SOL_SOCKET, SO_RCVTIMEO, &timeout, socklen_t(MemoryLayout<timeval>.size))
        setsockopt(client, SOL_SOCKET, SO_SNDTIMEO, &timeout, socklen_t(MemoryLayout<timeval>.size))
        var noSignal: Int32 = 1
        setsockopt(client, SOL_SOCKET, SO_NOSIGPIPE, &noSignal, socklen_t(MemoryLayout<Int32>.size))
        guard let request = readRequest(client) else {
            _ = sendResponse(client, status: "400 Bad Request", body: "Invalid request")
            return
        }
        guard request.method == "GET", request.path == ChatGPTAuthConfiguration.callbackPath else {
            _ = sendResponse(client, status: "404 Not Found", body: "Not found")
            return
        }
        guard request.host == "127.0.0.1:\(port)" else {
            _ = sendResponse(client, status: "400 Bad Request", body: "Invalid callback host")
            return
        }
        guard let components = URLComponents(string: "http://127.0.0.1:\(port)\(request.target)"),
              let items = components.queryItems else {
            _ = sendResponse(client, status: "400 Bad Request", body: "Invalid callback query")
            return
        }
        let states = items.filter { $0.name == "state" }.compactMap(\.value)
        let validState = states.count == 1
            && (Self.constantTimeEqual(states[0], expectedState)
                || Self.constantTimeEqual(states[0], expectedState + Self.onboardingStateSuffix))
        guard validState else {
            _ = sendResponse(client, status: "400 Bad Request", body: "Invalid sign-in state. Return to the browser tab that started sign-in.")
            return
        }
        func values(_ name: String) -> [String] {
            items.filter { $0.name == name }.compactMap(\.value)
        }
        let codes = values("code")
        let errors = values("error")
        let descriptions = values("error_description")
        let callback = ChatGPTCallback(
            code: codes.first,
            error: errors.first,
            errorDescription: descriptions.first,
            duplicateCode: codes.count > 1
        )
        _ = sendResponse(client, status: "200 OK", body: Self.successPage)
        finish(.success(callback))
    }

    private func readRequest(_ client: Int32) -> (method: String, target: String, path: String, host: String?)? {
        var data = Data()
        var buffer = [UInt8](repeating: 0, count: 4096)
        while data.count < 64 * 1024 {
            let count = buffer.withUnsafeMutableBytes { recv(client, $0.baseAddress, $0.count, 0) }
            if count > 0 {
                data.append(contentsOf: buffer[0..<count])
                if data.range(of: Data("\r\n\r\n".utf8)) != nil { break }
            } else if count == 0 {
                break
            } else if errno == EINTR {
                continue
            } else {
                return nil
            }
        }
        guard let headerEnd = data.range(of: Data("\r\n\r\n".utf8)),
              let text = String(data: data[..<headerEnd.lowerBound], encoding: .utf8) else { return nil }
        let lines = text.components(separatedBy: "\r\n")
        guard let requestLine = lines.first else { return nil }
        let parts = requestLine.split(separator: " ", maxSplits: 2, omittingEmptySubsequences: false)
        guard parts.count == 3, parts[2].hasPrefix("HTTP/1.") else { return nil }
        let method = String(parts[0])
        let target = String(parts[1])
        var host: String?
        for line in lines.dropFirst() {
            guard let colon = line.firstIndex(of: ":") else { continue }
            let name = line[..<colon].trimmingCharacters(in: .whitespaces).lowercased()
            let value = line[line.index(after: colon)...].trimmingCharacters(in: .whitespaces)
            if name == "host" { host = value }
        }
        let path = target.split(separator: "?", maxSplits: 1, omittingEmptySubsequences: false).first.map(String.init) ?? target
        return (method, target, path, host)
    }

    @discardableResult
    private func sendResponse(_ client: Int32, status: String, body: String) -> Bool {
        let bodyData = Data(body.utf8)
        let headers = "HTTP/1.1 \(status)\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: \(bodyData.count)\r\nCache-Control: no-store\r\nReferrer-Policy: no-referrer\r\nConnection: close\r\n\r\n"
        var response = Data(headers.utf8)
        response.append(bodyData)
        var offset = 0
        while offset < response.count {
            let count = response.withUnsafeBytes { raw -> Int in
                send(client, raw.baseAddress!.advanced(by: offset), response.count - offset, 0)
            }
            if count > 0 {
                offset += count
            } else if count < 0 && errno == EINTR {
                continue
            } else {
                return false
            }
        }
        return true
    }

    private static func constantTimeEqual(_ lhs: String, _ rhs: String) -> Bool {
        let left = Array(lhs.utf8)
        let right = Array(rhs.utf8)
        guard left.count == right.count else { return false }
        var difference = 0
        for index in left.indices {
            difference |= Int(left[index] ^ right[index])
        }
        return difference == 0
    }

    private static let successPage = """
    <!doctype html><html lang="en"><meta charset="utf-8"><title>Return to OpenDive</title>
    <style>body{font:17px system-ui;max-width:32rem;margin:18vh auto;padding:24px;color:#202123}h1{font-size:26px}</style>
    <h1>Return to OpenDive</h1><p>OpenDive will finish checking your ChatGPT connection. You can close this tab.</p></html>
    """
}
