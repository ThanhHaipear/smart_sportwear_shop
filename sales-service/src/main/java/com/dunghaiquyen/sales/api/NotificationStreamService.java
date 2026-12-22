package com.dunghaiquyen.sales.api;

import java.io.IOException;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.function.Supplier;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;

@Service
public class NotificationStreamService {
    private static final long TIMEOUT_MS = 15 * 60 * 1000L;
    private final ConcurrentHashMap<UUID, CopyOnWriteArrayList<SseEmitter>> clients = new ConcurrentHashMap<>();
    private final CopyOnWriteArrayList<SseEmitter> operationsClients = new CopyOnWriteArrayList<>();

    public SseEmitter register(UUID user) {
        SseEmitter emitter = new SseEmitter(TIMEOUT_MS);
        Runnable cleanup = () -> remove(user, emitter);
        emitter.onCompletion(cleanup);
        emitter.onTimeout(cleanup);
        emitter.onError(error -> cleanup.run());
        clients.compute(user, (key, active) -> {
            if (active == null) active = new CopyOnWriteArrayList<>();
            active.add(emitter);
            return active;
        });
        send(user, emitter, SseEmitter.event().name("ready").data("ok").reconnectTime(3000));
        return emitter;
    }

    public void changed(UUID user, String event) {
        broadcast(user, () -> SseEmitter.event().name(event).data("refresh"));
    }

    public void orderChanged(UUID user, UUID orderId) {
        broadcast(user, () -> SseEmitter.event().name("order-changed").data(orderId.toString()));
    }

    public SseEmitter registerOperations() {
        SseEmitter emitter = new SseEmitter(TIMEOUT_MS);
        Runnable cleanup = () -> operationsClients.remove(emitter);
        emitter.onCompletion(cleanup);
        emitter.onTimeout(cleanup);
        emitter.onError(error -> cleanup.run());
        operationsClients.add(emitter);
        sendOperations(emitter, SseEmitter.event().name("ready").data("ok").reconnectTime(3000));
        return emitter;
    }

    public void operationsOrdersChanged() {
        // Each operations role reloads its own authorized order list; no customer data is broadcast.
        operationsClients.forEach(emitter -> sendOperations(emitter, SseEmitter.event().name("order-changed").data("refresh")));
    }

    @Scheduled(fixedDelay = 15_000)
    public void heartbeat() {
        clients.forEach((user, active) -> active.forEach(
                emitter -> send(user, emitter, SseEmitter.event().comment("heartbeat"))));
        operationsClients.forEach(emitter -> sendOperations(emitter, SseEmitter.event().comment("heartbeat")));
    }

    private void broadcast(UUID user, Supplier<SseEmitter.SseEventBuilder> event) {
        List<SseEmitter> active = clients.get(user);
        if (active != null) active.forEach(emitter -> send(user, emitter, event.get()));
    }

    private void send(UUID user, SseEmitter emitter, SseEmitter.SseEventBuilder event) {
        try {
            emitter.send(event);
        } catch (IOException | IllegalStateException error) {
            remove(user, emitter);
        }
    }

    private void sendOperations(SseEmitter emitter, SseEmitter.SseEventBuilder event) {
        try {
            emitter.send(event);
        } catch (IOException | IllegalStateException error) {
            operationsClients.remove(emitter);
        }
    }

    private void remove(UUID user, SseEmitter emitter) {
        clients.computeIfPresent(user, (key, active) -> {
            active.remove(emitter);
            return active.isEmpty() ? null : active;
        });
    }
}
