"""Original manual hardware demo. Never run it during test discovery."""

from transport import Account
from mijiaAPI import mijiaDevice
import time


def main():
    api = Account()
    if not api.auth_data:
        raise SystemExit("请先运行 milight.py --login")
    light = mijiaDevice(api, dev_name="米家显示器挂灯2")

    # 读取当前状态
    print("当前开关:", light.on_2)
    print("当前亮度:", light.brightness)
    print("当前色温:", light.color_temperature)

    # 开灯
    light.on_2 = True

    # 测试亮度
    light.brightness = 20
    print("亮度调整为20%")
    time.sleep(3)

    light.brightness = 100
    print("亮度调整为100%")
    time.sleep(3)

    # 测试色温
    light.color_temperature = 2700
    print("切换为暖光")
    time.sleep(3)

    light.color_temperature = 6500
    print("切换为冷光")
    time.sleep(3)

    # 设置舒适的灯光
    light.brightness = 60
    light.color_temperature = 4000

    print("测试完成！")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("测试失败，请检查连接和米家登录状态。") from None
