module tb;
  logic clk = 0, en = 0;
  branch_demo dut(.*);
  initial begin
    for (int i = 0; i < 4; i++) begin
      en = $test$plusargs("drive") && i[0];
      #5 clk = 1;
      #5 clk = 0;
    end
    $finish;
  end
endmodule
