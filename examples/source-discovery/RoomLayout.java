import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Random;

final class RoomLayout {
    List<Integer> build(List<Integer> rooms, Random random) {
        var order = new ArrayList<>(rooms);
        for (int attempt = 0; attempt < 3; attempt++) {
            Collections.shuffle(order, random);
            if (order.size() > 1 && order.get(0) < order.get(1)) {
                return List.copyOf(order);
            }
        }
        return List.of();
    }
}
