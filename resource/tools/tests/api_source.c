#include <assert.h>
#include <stdio.h>

#include "services/control.h"

int main(void) {
    assert(api_source_supported(API_SOURCE_HTTP));
    assert(api_source_supported(API_SOURCE_BLE));
    assert(api_source_supported(API_SOURCE_USB));
    assert(API_SOURCE_USB == 2);
    puts("api_source: ok");
    return 0;
}
