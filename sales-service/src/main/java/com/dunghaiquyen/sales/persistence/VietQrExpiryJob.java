package com.dunghaiquyen.sales.persistence;

import java.util.UUID;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

/** Cancels unpaid VietQR orders once their payment window closes, which releases the reserved stock. */
@Component
public class VietQrExpiryJob {
    private static final Logger LOG = LoggerFactory.getLogger(VietQrExpiryJob.class);
    private final SalesWorkflowRepository orders;

    public VietQrExpiryJob(SalesWorkflowRepository orders) {
        this.orders = orders;
    }

    @Scheduled(fixedDelayString = "${sales.vietqr-expiry-delay-ms:30000}")
    public void expire() {
        for (UUID id : orders.expiredVietQrOrders(50)) {
            try {
                if (orders.expireUnpaidOrder(id)) LOG.info("Cancelled expired VietQR order {}", id);
            } catch (RuntimeException failure) {
                LOG.warn("Could not expire VietQR order {}: {}", id, failure.getMessage());
            }
        }
    }
}
