import Storage from './storage'
module.exports = {

  // 回显数据字典(返回key是否存在)
  selectDictValue(datas, value) {
    Object.keys(datas).some((key) => {
      if (datas[key].value == ('' + value)) {
        return true;
      }
    })
    return false;
  },

  // 回显数据字典(返回key对应的value)
  selectDictLabel(datas, value) {
    var actions = [];
    Object.keys(datas).some((key) => {
      if (datas[key].value == ('' + value)) {
        actions.push(datas[key].label);
        return true;
      }
    })
    return actions.join('');
  },

  // 回显数据字典(返回key对应的value)
  selectDictLabelChar(datas, value , charStr) {
    var actions = [];
    Object.keys(datas).some((key) => {
      if (datas[key].value == ('' + value)) {
        actions.push(datas[key][charStr]);
        return true;
      }
    })
    return actions.join('');
  },

  // 回显数据字典（返回value数组对应的所有值，用separator分隔）
  selectDictLabels(datas, value, separator) {
    if (typeof (value) == "undefined" || value == null || value == '') {
      return ""
    }
    var actions = [];
    var currentSeparator = undefined === separator ? "," : separator;
    var temp = value.split(currentSeparator);
    Object.keys(value.split(currentSeparator)).some((val) => {
      Object.keys(datas).some((key) => {
        if (datas[key].value == ('' + temp[val])) {
          actions.push(datas[key].label + currentSeparator);
        }
      })
    })
    return actions.join('').substring(0, actions.join('').length - 1);
  }
}