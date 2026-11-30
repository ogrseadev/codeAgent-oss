import java.util.concurrent.CompletableFuture;

class Payment {
    @PostMapping("/settle") void settle(boolean accepted) {
        if (accepted) {
            charge(10);
        } else {
            reject();
            return;
        }
        CompletableFuture<Void> inventory = CompletableFuture.runAsync(() -> reserve());
        CompletableFuture<Void> coupon = CompletableFuture.runAsync(() -> redeem());
        try {
            CompletableFuture.allOf(inventory, coupon).join();
        } catch (RuntimeException failure) {
            compensate();
        }
    }
    void charge(int amount) {}
    void charge(String reference) {}
    void reject() {}
    void reserve() {}
    void redeem() {}
    void compensate() {}
}

@interface PostMapping { String value(); }
