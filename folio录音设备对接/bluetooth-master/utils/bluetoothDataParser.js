/**
 * 蓝牙数据解析器
 * 根据协议：帧头(0xAA55) + 版本(0x01) + 命令字(2B) + 数据长度(2B大端) + 流水号(2B) + 数据内容(nB) + CRC16(2B小端)
 * 自动处理分包，返回完整帧
 */
class BluetoothDataParser {
  constructor() {
    this.buffer = new ArrayBuffer(0); // 内部缓冲区
  }

  /**
   * 拼接两个 ArrayBuffer
   */
  _concatBuffer(buffer1, buffer2) {
    const tmp = new Uint8Array(buffer1.byteLength + buffer2.byteLength);
    tmp.set(new Uint8Array(buffer1), 0);
    tmp.set(new Uint8Array(buffer2), buffer1.byteLength);
    return tmp.buffer;
  }

  /**
   * 将 ArrayBuffer 转为十六进制字符串
   */
  _bufferToHex(buffer) {
    const bytes = new Uint8Array(buffer);
    return Array.from(bytes).map(b => b.toString(16).padStart(2, '0')).join('');
  }

  /**
   * 解析新收到的数据，返回本次解析出的完整帧列表（十六进制字符串）
   * @param {ArrayBuffer} newData 新接收的数据
   * @returns {string[]} 完整帧的十六进制字符串数组
   */
  parse(newData) {
    this.buffer = this._concatBuffer(this.buffer, newData);
    const frames = [];
    const view = new DataView(this.buffer);
    let offset = 0;

    while (this.buffer.byteLength - offset >= 7) { // 至少需要7字节才能读取数据长度（帧头2+版本1+命令字2+数据长度2）
      // 检查帧头是否为 0xAA55（大端序）
      const header = view.getUint16(offset, false);
      if (header !== 0xAA55) {
        // 帧头不匹配，向后移动一个字节继续查找（简易同步）
        offset++;
        continue;
      }

      // 读取数据长度（大端序）
      const dataLen = view.getUint16(offset + 5, false);
      const totalLen = 11 + dataLen; // 完整帧长度 = 帧头2 + 版本1 + 命令字2 + 数据长度2 + 流水号2 + 数据内容n + CRC2 = 11 + n

      if (this.buffer.byteLength - offset >= totalLen) {
        // 提取完整帧
        const frameBuffer = this.buffer.slice(offset, offset + totalLen);
        frames.push(this._bufferToHex(frameBuffer));
        offset += totalLen;
      } else {
        // 数据不足，等待后续包
        break;
      }
    }

    // 移除已处理的数据
    if (offset > 0) {
      this.buffer = this.buffer.slice(offset);
    }
    return frames;
  }

  /**
   * 从完整帧中提取数据内容（十六进制字符串）
   * @param {string} frameHex 完整帧的十六进制字符串
   * @returns {string} 数据内容的十六进制字符串
   */
  extractDataFromFrame(frameHex) {
    const bytes = new Uint8Array(frameHex.match(/../g).map(b => parseInt(b, 16)));
    const dataLen = (bytes[5] << 8) | bytes[6]; // 数据长度字段位于索引5~6（大端）
    // 数据内容从索引9开始（帧头2+版本1+命令字2+数据长度2+流水号2）
    const dataBytes = bytes.slice(9, 9 + dataLen);
    return Array.from(dataBytes).map(b => b.toString(16).padStart(2, '0')).join('');
  }

  /**
   * 重置缓冲区（例如断开连接时调用）
   */
  reset() {
    this.buffer = new ArrayBuffer(0);
  }
}

// 导出（根据实际环境使用 module.exports 或直接使用）
module.exports = BluetoothDataParser;