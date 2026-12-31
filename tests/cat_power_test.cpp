// CATONIX the cat's rules (title/cat_power_rules.h), on made-up numbers.
#include "title/cat_power_rules.h"
#include <cstdio>
#include <cstdlib>
using namespace cafe::title::cat_power;
void check(bool ok, int line) {
    if (!ok) std::fprintf(stderr, "cat_power_test: line %d\n", line), std::abort();
}
#define CHECK(x) check(x, __LINE__)
int main() {
    // What character.ini says, as own/importer.py writes it.
    Power cat;
    cat.strength = factor("3");
    cat.armour = factor("0.4");
    cat.heal = heal_of("Cat_milk:28:82:90");
    cat.floor = floor_of("3:-43.0,0.0,-0.0:197.8 5:8.6,0.0,234.1:266.6");
    CHECK(cat.any() && !Power{}.any());
    CHECK(cat.heal.move == "Cat_milk" && cat.heal.first == 28 && cat.heal.last == 82 && cat.heal.health == 90);
    CHECK(cat.floor.size() == 2 && cat.floor[1].bone == 5 && cat.floor[1].at[2] == 234.1f && cat.floor[0].radius == 197.8f);
    // What is no such line changes nothing.
    CHECK(factor("nonsense") == 1 && factor("-3") == 1 && factor("nan") == 1 && factor("1000") == 1);
    CHECK(heal_of("Cat_milk").health == 0 && heal_of("Cat_milk:82:28:90").health == 0 && heal_of("").health == 0);
    CHECK(floor_of("x 3:1,2:4 3:1,2,3:-5 9999:0,0,0:5").empty());
    // Hits: his, on him, his on another cat, and everybody else's as they are.
    CHECK(percent(&cat, nullptr) == 300 && percent(nullptr, &cat) == 40 && percent(&cat, &cat) == 120);
    CHECK(percent(nullptr, nullptr) == 100);
    // The milk: all of it over the drink, each frame once, none held still.
    Drink drink;
    int given = 0;
    for (int frame = 1; frame <= 110; ++frame) {
        const int gain = drink.step(cat.heal, true, frame);
        CHECK(gain >= 0 && gain <= 2 && (frame >= 28 || gain == 0) && (frame <= 82 || gain == 0));
        given += gain;
        CHECK(drink.step(cat.heal, true, frame) == 0);
    }
    CHECK(given == 90);
    drink.step(cat.heal, false, 1);
    for (int frame = 1; frame <= 40; ++frame) given += drink.step(cat.heal, true, frame); // (hit after a few sips)
    CHECK(given == 90 + 90 * 13 / 55);
    given = 0;
    for (int frame = 1; frame <= 110; ++frame) given += drink.step(cat.heal, true, frame); // (the same move again at once)
    CHECK(given == 90);
    // The floor: the deepest ball counts; one above it, or a bone that is not there, does not.
    const auto at = [](float hips, float head) {
        return [=](uint32_t bone, const float*) { return bone == 3 ? hips : head; };
    };
    CHECK(lift(cat.floor, at(900, 1200)) == 0);
    CHECK(std::fabs(lift(cat.floor, at(150, 200)) - 66.6f) < .01f);
    CHECK(lift(cat.floor, at(-5000, 0)) == kMostLift);
    CHECK(lift(cat.floor, at(INFINITY, INFINITY)) == 0 && lift({}, at(0, 0)) == 0);
    std::puts("The cat's power, milk and floor: PASS");
}
